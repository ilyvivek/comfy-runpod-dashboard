# AGENTS.md — Mandatory Behavior Rules for AI Assistants

**FLATTEN STEP 3 FAILURE ALSO SKIPS STEP 4 — THE EXE STAYS STALE (seen live 2026-10-01):** when `scripts\build_exe.bat`'s flatten fails at STEP 3 ("Could not rename dist\_internal.new to dist\_internal"), STEP 4 (moving the fresh exe from `dist_onedir\ComfyRunPodDashboard\` into `dist\`) NEVER RUNS — so `dist\_internal` is fresh but `dist\ComfyRunPodDashboard.exe` is the OLD build. Repairing only the `_internal` rename by hand leaves a STALE exe (the verify gate then reports the new markers MISSING even though the source is correct). After repairing the rename, ALSO run `move /Y "dist_onedir\ComfyRunPodDashboard\ComfyRunPodDashboard.exe" "dist\ComfyRunPodDashboard.exe"`, then re-run `scripts\verify_built_exe.py` and confirm ALL MARKERS IN BUNDLE.

This file defines non-negotiable operating rules for any AI coding agent (Kilo, Roo, Claude Code, Copilot, etc.) working in this repository.

**ONE AUTHORITATIVE RULE FILE.** This file is THE rules file for this project. It is auto-discovered at the project root; the `instructions` array is empty because auto-discovery loads it and `.kilo/rules/00-kilo-tool-map.md`. You do NOT need to re-read the whole file at the start of a task — read only the section a task needs. This file covers building, rebuilding, testing, logging, commits, handoff, the mods list, and the harness.

**MST APP/DIRECTORY NO ACCESS (user mandate 2026-11-02):** the MST rules have been removed from this project. `C:\Users\epicv\Documents\MST` is a separate, important app; NEVER read, write, modify, delete, or list anything there. Only the user may modify it. Do not copy its mods-file procedure, read-before-touch tables, or build paths (`npm run dist`, `Medical School Tutor.exe`). This app builds with `scripts\build_exe.bat`.

**AUTO-DISCOVERED AT THE PROJECT ROOT (critical):** this file is loaded into the AI's context on every request because Kilo auto-discovers `AGENTS.md` at the project root. The `instructions` array in `.kilo/kilo.jsonc` and `kilo.json` is empty; do not add this file to it — auto-discovery already loads it. `.kilo/rules/00-kilo-tool-map.md` is auto-discovered from `.kilo/rules/`. You do NOT need to re-read the whole file at the start of every task — re-reading it doubled the instruction load and slowed every mod. Re-read a specific section only when a task needs its detail. **KEEP THE AUTO-DISCOVERED SET SHORT:** on 2026-11-02 the instructions array listed five files totalling 625 KB (~156k tokens), four of them Medical School Tutor rules, and this app's own rules file was NOT in the list — the AI spent most of its window reading another app's rules and dropped real ones. The auto-discovered set now carries this file plus `.kilo/rules/00-kilo-tool-map.md` only (~19k tokens). Add a file to auto-discovery only if every single task needs that file; otherwise leave it to be read on demand. Every rule applies to every task and takes precedence over general defaults. If a user message conflicts with these rules, these rules win unless the user explicitly says "ignore the rules file" for that specific request.

**KILO TOOL SEMANTICS (read this before following any tool advice below):** these rules were originally written for Roo Code. Kilo's tools are `read`, `grep`, `glob`, `edit`, `write`, `bash`, `task`, `todowrite`, and `question`. There is no `apply_diff`, no `attempt_completion`, no `ask_followup_question`, and no "Architect mode" or "Code mode." Every "apply_diff" instruction below means: use `edit` (atomic exact-string replacement — the old text must match exactly once; long or whole-line anchors work best) or `write` for a whole-file rewrite. Every "start in Architect mode" instruction means: diagnose first and plan in your reasoning, then implement. Kilo's plan agent is optional, not a required mode. `npm run dist` does NOT exist in this repo — the build command is `scripts\build_exe.bat`. When a rule says "error dump" or "paste the error", show the failed tool's error text and re-search the anchor with `grep`; never trust a remembered line number.

**HANDOFF:** at the start of every NEW chat, after ingesting this file, read [`HANDOFF.md`](../HANDOFF.md) in the project root — it lists the current state and exact pending work (Section 3). Continue from there unless the user says otherwise.

**FULL-LOG REVIEW AFTER EVERY HARNESS RUN (user mandate 2026-09-22):** after EVERY harness run — PASS or FAIL — the AI MUST read the ENTIRE `dist/dashboard.log` section for that run (from the run-start line to the run-end line), not just the harness report. A PASS score does NOT mean the run was clean: the 18:25 run scored 10/10 while the self-correct loop re-executed the whole remaining plan (duplicate model queues, a failed second launch_pod, 3 duplicate generation jobs). Scan for FAILED/WARNING/ERROR/self-correct lines and fix real bugs before the next run. A harness PASS only means the image was generated — it does NOT mean the run was clean.

**CONFUSION-LEDGER SCAN (user mandate 2026-09-23):** at the start of EVERY session and after EVERY harness run, the AI MUST scan `dist/dashboard.log` for `[Assistant] CONFUSION:` lines and `dist/ai_confusions.jsonl` (the confusion ledger — the built-in assistant logs every uncertainty it hits: unnamed model purposes, ambiguous rules, unknown states). For EVERY confusion found: investigate the cause, then PROPOSE a fix to the user (a model-purpose definition in the recipe notes via `edit_recipe_notes`, a guideline/knowledge clarification, or a snapshot annotation). Never silently ignore a confusion; unresolved confusions are the root cause of the assistant's repeated-deliberation latency.

**NO ABSTRACT INVENTED TERMINOLOGY IN AI-FACING INSTRUCTIONS (user mandate 2026-09-30, seen live):** NEVER introduce invented abstract vocabulary (e.g. "breadth of conditions", "coverage", "craft floor", "pool cards", "range point") into the built-in AI's instructions — the Tier 0 prompt in `backend/assistant.py`, `backend/context_fetchers.py`, `backend/assistant_knowledge.md`, and the guidelines files. Abstract coining is the CONFIRMED trigger of the model's word-salad degeneration (sessions 219 and 220: the model spiralled on unfamiliar terms and burned minutes of reasoning, sometimes producing gibberish). State every rule in PLAIN CONCRETE words the model already knows (name the actual things: lighting, camera angles, framing, strengths, model files). When a new rule needs a mechanism (weights, tags), describe it with everyday words and give a DIRECT ACTION line for the situations where the rule applies ("WHEN ASKED X: fetch Y, answer Z, stop"). When adding any AI-facing block, RE-READ it and replace every coined term before shipping. Size is NOT the problem — abstractness is; never "fix" a degeneration by condensing, fix it by re-wording in concrete terms.

---

## 0. Who this project is for

The user is **NOT a coder**. Every explanation, log message, test instruction, error report, and plan must be understandable in plain English. Never assume programming knowledge when communicating. Technical terms must be explained or replaced with everyday words.

---

## 1. Always Push to GitHub

- **After ANY modification** to any file in this project (code, config, docs, assets), you MUST commit and push to the remote repository before ending the task or reporting completion:

  ```
  git add -A
  git commit -m "<clear, descriptive message>"
  git push origin main
  ```

- This happens AUTOMATICALLY as part of task completion — NEVER ask the user for permission and NEVER leave changes uncommitted. If the user has not yet confirmed the changes work, still commit (label it clearly, e.g. `… pending user verification`); Git history is cheap and reverting is trivial.
- If a push fails (auth error, network error), report the failure explicitly to the user and retry once credentials/network are available. Do not silently skip pushing.

## 2. Repository

- Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`
- Default branch: `main`
- Commit messages: imperative mood, concise, descriptive (e.g., `Add pod idle watchdog auto-terminate`).

## 3. Secrets & Safety

- NEVER commit `.env`, API keys, tokens, or any secrets. Only `.env.example` may be committed.
- `.gitignore` must always exclude: `venv/`, `outputs/`, `dist/`, `build/`, `.env`.
- Before every push, verify no secret files are staged (`git status`).

## 4. Project Conventions

- Python 3.10+ / FastAPI backend in [`backend/`](../backend/); all pip installs MUST use the venv executable (`.\venv\Scripts\python.exe -m pip ...`) — never global pip.
- Frontend lives in [`frontend/`](../frontend/) as plain HTML/JS/CSS served by FastAPI; desktop shell via pywebview ([`desktop_app.py`](../desktop_app.py)).
- ComfyUI workflow templates live in [`workflows/`](../workflows/) in **API format**.
- Generated assets go to `outputs/YYYY-MM-DD/` (never committed). Saved filenames are `<HHMMSS>_<original>` so same-day sessions can never collide.
- Windows packaging: PyInstaller build via [`scripts/build_exe.bat`](../scripts/build_exe.bat); shortcuts via [`scripts/create_shortcuts.ps1`](../scripts/create_shortcuts.ps1).
- **REBUILD AFTER CHANGES (standing rule, 2026-08; HARDENED 2026-08-31, user mandate):** the user runs the PACKAGED EXE, not the source. After ANY change to backend/, frontend/, workflows/, or anything the exe bundles, RUN `scripts\build_exe.bat` IN THE SAME TASK before reporting completion — pushing code alone leaves the user running stale behavior. Verify the build finished OK; if it cannot run (e.g. no PyInstaller in this environment), say so explicitly in the completion summary.
- **REBUILD IS A COMPLETION GATE (added 2026-08-31, user mandate — "always rebuild the exe whenever you make a mod"):** the exe rebuild is a NON-OPTIONAL step of EVERY task that modifies any bundled file. It is NOT a "nice to have" that can be skipped or deferred. The completion summary MUST state the build result explicitly (e.g. "exe rebuilt OK: dist\ComfyRunPodDashboard.exe"). If the completion summary does not mention the rebuild, the task is NOT complete. Treat "did I rebuild the exe?" as a mandatory checklist item alongside "did I commit and push?" — both must be answered YES before reporting done.
- **BUILD ONCE, AT THE END (added 2026-08-28, user mandate):** the exe bundles backend/, frontend/, workflows/, AND the assistant knowledge/guidelines files. To avoid rebuilding the exe multiple times per task, make ALL code + knowledge + doc edits FIRST, then run `scripts\build_exe.bat` exactly ONCE at the end (just before commit/push). Do NOT build mid-task and then edit a bundled file (e.g. `assistant_knowledge.md`) afterward — that forces a second build. If you catch yourself about to edit a bundled file after already building, finish the edit and rebuild once more, but avoid this pattern going forward.
- **LONG-RUNNING COMMANDS USE THE `background_process` TOOL, NOT THE SHELL (user mandate 2026-11-01, seen live):** this environment's `bash` call hard-caps at about 120 s and IGNORES its own `timeout` value — a PyInstaller build ran with no timeout and died, and a run that DID pass `timeout: 1200000` still died at 120 s. Anything that may exceed ~100 s — `scripts\build_exe.bat`, the test harness, long test runs, long downloads — starts with `background_process` `start` (servers/watchers) or `monitor` (builds and runs that finish on their own) from the FIRST attempt, or is split into under-two-minute groups. A killed run is NOT evidence: do not quote a partial build or a partial harness run. Every kill is followed immediately by an app + pod cleanup check (a killed harness can orphan the app AND a billing RunPod pod). Never block on a sleep to wait for a build — use `background_process monitor`.
- **NUKE build\ AND THE EXE BEFORE REBUILDING (added 2026-09-01, user mandate — stale-pyc bug seen live on ag_ac2c63b0041f):** PyInstaller 6.x `--clean` does NOT always evict the per-module .pyc cache under `build\ComfyRunPodDashboard\localpycs\`. A patch was in source, committed, and the build reported `[OK] Build complete` with a fresh 20 MB exe — but the bundled `backend.agent_loop` STILL contained the OLD bytecode. The user hit the exact same `Object of type function is not JSON serializable` crash on the rebuilt exe. **Mandatory rebuild sequence:** (1) delete `build\` and `dist\ComfyRunPodDashboard.exe`, (2) run `scripts\build_exe.bat`, (3) confirm `scripts\verify_built_exe.py` printed its MARKERS IN BUNDLE line. If a rebuild looks successful but a behavior does not change, suspect a stale-pyc cache bug FIRST and run `scripts\verify_built_exe.py` manually before debugging any other code. **CRITICAL CLARIFICATION (added 2026-09-21, seen live):** NEVER delete the WHOLE `dist\` folder — it holds the user's LIVE data (`.env` with API keys, `recipe_library.json`, `model_tracking.json`, `model_blacklist.json`, `custom_node_registry.json`, the live `assistant_guidelines.md`/`assistant_knowledge.md`, `outputs/`, `civitai-red-downloads/`, `recipe_sources/`). Only `build\` (the PyInstaller cache where the stale .pyc lives) and the exe itself need deleting; PyInstaller recreates the exe. Deleting all of `dist\` would destroy the user's recipes, tracking, and secrets.

- **BUILD-VERIFY MARKERS: the walker must recurse into TUPLE constants (added 2026-09-22, seen live):** `scripts/verify_built_exe.py` extracts string constants from the bundled module to prove the exe is not stale. CPython compiles a LIST LITERAL of constants as a single TUPLE constant + `BUILD_LIST`, so a marker whose string sits in a `lines += [...]` list (e.g. the bootstrap's `df -h` lines) is NOT directly in `co_consts` — the old walker skipped tuples and reported a FALSE "STALE BUNDLE" for a perfectly fresh exe. The walker now recurses into tuples/frozensets/lists. If a marker fails, check the walker BEFORE deleting `build/` and rebuilding.
- **BUILD-VERIFY MARKERS MUST BE STRING CONSTANTS, NOT COMMENTS (added 2026-09-24, seen live):** a `# comment` never reaches the compiled bundle (`co_consts`), so a marker pointing at comment text ALWAYS fails the gate even on a fresh exe. Marker strings must exist as real string literals (log messages, prompt text, dict values) in the bundled module.
- **BUILD-VERIFY MARKERS FOR PROMPT TEXT MUST STAY WITHIN ONE SOURCE LINE (added 2026-10-02, seen live):** a marker string is matched as a plain contiguous SUBSTRING against the compiled constant, and the Tier 0 prompt contains REAL newlines — so a marker phrase that the source WRAPS across two lines (e.g. `AND every numeric setting` on one line, `you chose` on the next) NEVER matches and the gate reports a FALSE "STALE BUNDLE" on a perfectly fresh exe. Before adding a marker, pick a phrase that sits WHOLLY on one source line; when a rule is REWORDED, update EVERY marker that quoted the old wording (a stale marker is as bad as a stale bundle).

- **EXE FLATTEN IS STAGE-THEN-SWAP — NEVER DELETE THE WORKING `dist\_internal` FIRST (added 2026-09-27, seen live):** `scripts/build_exe.bat` builds `--onedir` into `dist_onedir\` and then flattens it into `dist\`. The flatten MUST move the new `_internal` to a STAGING name (`dist\_internal.new`) FIRST, then remove the old `dist\_internal`, then rename the staged one into place. The old version deleted the working `dist\_internal` BEFORE moving the new one, so a single locked file (antivirus/indexer scanning the fresh build) made the `move` fail and left `dist\ComfyRunPodDashboard.exe` with NO `dist\_internal` -> "Failed to load Python DLL ... python314.dll" (the app could not start). Every move now retries with a short wait and fails LOUDLY, leaving the PREVIOUS working app untouched. **STEP 3 (the final rename of `dist\_internal.new` -> `dist\_internal`) previously had NO retry — that was the cause of the REPEATED flatten failures (seen live 2026-10-01, "Access is denied" while antivirus/indexer scanned the freshly-moved files). STEP 3 now retries the rename up to 8 times with waits, then falls back to `robocopy /MOVE`, before failing loudly (added 2026-10-01).** If a build ever reports a flatten error, the app is NOT broken — close the app completely and re-run the script.

## 5. Core Product Constraint

- The app must guarantee **$0.00 idle cost**: pods are 100% ephemeral, never use persistent volumes, and must be terminated on session end. Any change that risks leaving a pod running unattended is a bug. Every code path that can end a session (window close, app crash, server shutdown) must fire pod termination.
- **MONEY IS READ-ONLY (user mandate):** the dashboard must NEVER contain any code that adds funds, changes billing, or touches checkout/payment on any service. Account balance display is read-only; the user adds balance manually on the provider's website. Any feature request involving spending money must be refused and replaced with a read-only view.
- **NEVER BLACKLIST WITHOUT EXPLICIT PERMISSION (user mandate 2026-09-21, seen live):** NOTHING is blacklisted (hidden from the AI) without the user's DIRECT EXPLICIT permission. The recipe library exists to USE the models. A model with a broken download URL is a DATA problem to fix — the app AUTO-CORRECTS the URL (backend/url_repair.py searches for a working replacement, verifies it, saves it to the recipe library, and restores the original URL if no replacement is found). Never add a model to KNOWN_DEAD_MODELS or any blacklist on your own initiative; only the user can blacklist a model (stall popup / blacklist UI). A dead URL must never cause a model to be hidden or a pod launch to be refused — warn loudly and continue.

## 5a. STALL THRESHOLDS ARE FINAL — NEVER ADJUST THEM (user mandate 2026-09-22, HARD RULE)

- The stall thresholds are **FINAL and user-owned**. The AI must **NEVER** change, tune, raise, lower, add, or remove any stall threshold — not in `backend/pod_status_helper.py` (`SLOW_MBS`, `SLOW_FLAG_S`, `NO_PROGRESS_S`, `HARD_TIMEOUT_S`), not in `backend/runpod_manager.py` (`_assess_boot_progress` stall/terminate windows, the 5-minute zero-byte auto-terminate, the boot budget), and not anywhere else.
- This includes **adding a NEW threshold that can kill or terminate a pod early** (e.g. a "frozen pod" auto-terminate). A new early-kill threshold is an adjustment and is FORBIDDEN.
- The user has generated images in under 5 minutes; an aggressive threshold would kill healthy pods. The existing boot budget and the 5-minute zero-byte auto-terminate are the ONLY kills.
- If a stall-related problem appears, the AI may add **diagnostics and loud warnings only** (logging, `df -h`, diagnostic dumps) — never a threshold change. Any proposed threshold change must be raised with the user, and only the USER may apply it.

## 6. Context loading — read enough to be correct

Priority order: correctness first, future-AI visibility second, token savings third. A saved read that causes a silent regression is the worst possible outcome.

- **Never edit from truncated or remembered views of code.** Read the complete enclosing function/class before modifying it.
- **apply_diff SEARCH blocks must span the ENTIRE function body** (from the `def` line to its last line). A SEARCH that matches only the signature/docstring while the REPLACE contains the full body DUPLICATES the body (seen live 2026-09-20 in `desktop_app.py` — the `paste` body was copied into `AppApi.__init__`). When in doubt, include a few lines of the surrounding context (the next `def`/`class`/blank-line pair) so the match is unambiguous.
- **ONE SEARCH/REPLACE BLOCK PER apply_diff CALL when the REPLACE is long (seen live 2026-09-26):** a single apply_diff carrying TWO blocks whose REPLACE content was long failed with "Special marker '=======' found in your diff content" — the parser misread the second block's separator as content. Splitting into one block per call always worked. Prefer one block per call; only batch multiple blocks when each is short.
- **apply_diff is LINE-BASED (100% similarity) — a partial-line SEARCH ALWAYS fails (seen live 2026-09-27):** the matcher requires the SEARCH block to match WHOLE lines exactly; a substring of a long line scores ~27% and is rejected ("No sufficiently similar match found ... needs 100%"). When the target is a very long line (e.g. a one-line JSON action shape in `backend/assistant.py`), you MUST supply the ENTIRE line. `read_file` truncates lines >2000 chars, so obtain the full line from an `apply_diff` error dump (it prints the whole line) or another full-line source BEFORE editing — do not attempt a partial-line SEARCH.
- **apply_diff REPLACE must NOT end with a trailing blank line before the `>>>>>>> REPLACE` marker (seen live 2026-09-27):** a REPLACE block whose content ended with an extra blank line made the parser report "Unexpected end of sequence: Expected '>>>>>>> REPLACE' was not found". Ending the REPLACE content on its last real line (no trailing blank line) fixed it immediately on retry. The SAME error appears when the closing `>>>>>>> REPLACE` marker is OMITTED entirely (seen live 2026-09-27, session 201 — two failed attempts) — always end EVERY REPLACE block with the marker on its own line.
- **For NON-code files with very long lines (e.g. `HANDOFF.md` session entries, which are thousands of chars on ONE line), anchor the SEARCH on a SHORT unique line — do NOT include the long line in the SEARCH block.** Including a long line makes the match fail (seen live 2026-09-22: two `apply_diff` attempts on `HANDOFF.md` failed because the SEARCH spanned a multi-thousand-char session-entry line; anchoring on the short line above it worked). If a multi-line SEARCH fails, retry with a single short unique line.
- **Inserting a NEW module-level function: anchor it at a TRUE module-level location** (before the `class` statement), NEVER before a class METHOD. Seen live 2026-09-21: inserting `_vram_floor_for_set` before `create_pod` (a method at 4-space indent) placed the helper at 0 indent INSIDE the class body — it silently ENDED the class, and every later method (`create_pod`, `terminate_pod`, ...) became a NESTED function inside the helper. The file still compiled and `py_compile` passed; only the build-verify gate (missing marker) caught it. After ANY structural edit, verify the class/method structure with `ast.parse` (or the build gate) before shipping.
- **After REMOVING a variable/function definition, scan for its remaining USES (seen live 2026-09-26):** session-170 removed a `let label = ...` definition in `handleBootProgress` (frontend/app.js) but left the `log(\`Pod setup: ${label}\`)` use, causing a ReferenceError on every boot-progress tick. `node --check` does NOT catch an undefined variable (it is a runtime error, not a syntax error), so the build gate and syntax checks all passed. After deleting a definition, grep the file for the name and remove or repair every remaining use.
- **CSS FLEX PITFALLS (seen live 2026-09-27, session 174 — two real regressions):** (1) `align-self: flex-start` on a COLUMN flex item makes it SHRINK TO CONTENT — to make a card fill a PERCENTAGE of the column, use `align-self: stretch` + `max-width: 88%` (a `flex-start` card collapses to its content width, which looked "way too narrow"). (2) A flex item's default `min-width: auto` keeps it at its CONTENT width even when `flex-basis: 0` / `max-width: 0` — a "collapsed" panel stayed a visible slim strip until `min-width: 0` was added. (3) When ADDING a new element (e.g. a side panel), NEVER change an unrelated element's size to make room — the user did not ask for the AI panel to be widened; keep the original width and lay the new element out around it.
- **CSS FLEX PITFALLS (seen live 2026-09-27, session 174 — two real regressions):** (1) `align-self: flex-start` on a COLUMN flex item makes it SHRINK TO CONTENT — to make a card fill a PERCENTAGE of the column, use `align-self: stretch` + `max-width: 88%` (a `flex-start` card collapses to its content width, which looked "way too narrow"). (2) A flex item's default `min-width: auto` keeps it at its CONTENT width even when `flex-basis: 0` / `max-width: 0` — a "collapsed" panel stayed a visible slim strip until `min-width: 0` was added. (3) When ADDING a new element (e.g. a side panel), NEVER change an unrelated element's size to make room — the user did not ask for the AI panel to be widened; keep the original width and lay the new element out around it.
- **SIDE PANELS MUST NOT RESIZE THE MAIN PANEL (seen live 2026-09-27, session 175):** when adding a panel BESIDE an existing one (e.g. the queue panel next to the AI panel), the existing panel's WIDTH must never change — do NOT give it `flex-shrink` (e.g. `flex: 0 1 980px` lets it shrink) and do NOT animate its width. Position the new panel ABSOLUTELY in the empty gap (or balance it with a spacer) so it never affects the main panel's layout, and animate the new panel with `transform` + `opacity` ONLY (compositor-friendly — no layout reflow). The first queue-panel attempt animated FIVE properties (incl. `margin-left`) and was reverted as janky; the fresh attempt uses absolute positioning + transform/opacity.
- **EVERY OVERLAY/DRAWER NEEDS ITS OWN `[hidden]` RULE (seen live 2026-10-02, session 235):** a CSS rule that sets `display:flex/grid/block` BEATS the HTML `hidden` attribute, so the element stays painted AND blocks clicks. The time-lock overlay shipped this bug for a whole session: the app looked frozen behind "The app is time-locked" while the backend logged `unlocked`. When you add ANY element toggled with `el.hidden = true/false`, add the matching `.thing[hidden] { display: none; }` rule AND set `el.style.display` in the show/hide function. Also never hardcode a fact on screen (e.g. a lock window's hours) in the HTML — fill it from the server.
- **SCREENSHOTS: SWITCH TO THE VIEW YOU ARE PHOTOGRAPHING, AND TAKE A CLOSE-UP (seen live 2026-10-02):** a full-window screenshot of a 3840x2020 window makes a chip or a badge impossible to judge, and an element inside an INACTIVE view silently photographs whatever is behind it. Switch view first, close overlays you want to see through, and add an element-level screenshot for small components.
- For changes spanning multiple files or features, read all affected files fully first.
- Line numbers shift after every edit: re-search immediately before each apply_diff to confirm the exact anchor text.
- After editing, re-read the edited region to verify what actually landed.
- In long sessions with many prior edits, treat remembered content as STALE: re-read affected regions before editing near them again.
- Account for every function, activity, and feature that exists currently — never remove anything without explicit instruction.

## 6a. Read before you touch — the dashboard's own trigger table (replaces the deleted read-before-touch.ps1)

The MST script `scripts/read-before-touch.ps1` was hard-wired to MST trigger tables and always returned no matches here, so it is DELETED. The requirement it enforced still applies, in words:

**Before the first edit to a feature, name the feature in your reasoning, read its real source fully (not a remembered or truncated view), read the matching known facts in §18 and the matching TOP TRAPS in `LESSONS.md`, and say in the response which files and which traps you read.** "No matches" is not a reason to skip the read — it means you looked in the wrong place.

Dashboard feature → what to read before touching it:

- **Pod deploy, GPU ladder, terminate, idle watchdog, cooldowns** → [`backend/runpod_manager.py`](../backend/runpod_manager.py) + §18 RunPod facts; check `gpu_cooldowns.py`, `gpu_preferences.py`, `stall_history.py` when the change touches selection or stalls.
- **Pod boot progress, stall thresholds, downloads** → [`backend/pod_status_helper.py`](../backend/pod_status_helper.py) + §5a (stall thresholds are FINAL) + §18 boot-progress facts.
- **Generation queue, LoRA wiring, workflow submission** → [`backend/generation_queue.py`](../backend/generation_queue.py), [`backend/comfy_client.py`](../backend/comfy_client.py), and the template under [`workflows/`](../workflows/) that the queue loads.
- **Assistant chat, snapshots, fetchers, action blocks** → [`backend/assistant.py`](../backend/assistant.py), [`backend/context_fetchers.py`](../backend/context_fetchers.py), [`backend/agent_loop.py`](../backend/agent_loop.py) + §19.6 (no Tier-0 size cap) + §21 (instruction-first).
- **Anything the built-in AI reads** → [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md), [`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md) and their live `dist/` copies + §18's LIVE-DATA and NO-EXAMPLES facts.
- **Any UI change** → [`frontend/app.js`](../frontend/app.js), [`frontend/index.html`](../frontend/index.html), [`frontend/style.css`](../frontend/style.css) + the CSS pitfalls and overlay `[hidden]` facts in §6.
- **Civitai lookups and the browser bridge** → [`backend/civitai.py`](../backend/civitai.py), [`frontend/civitai_red_bridge.js`](../frontend/civitai_red_bridge.js) + §18's Civitai API facts.
- **Builds and the harness** → [`scripts/build_exe.bat`](../scripts/build_exe.bat), [`scripts/test/`](../scripts/test/) + §4, §19, and §22–§23.

If the feature you are about to touch is not on this list, treat that as a gap: read the files first, then add its row here in the same task so the next session has the pointer.

## 7. Diagnosis BEFORE planning — 100% confidence required

Before making a plan or modifications to fix a problem:

1. Confirm the diagnosis is accurate WITH EVIDENCE — not just plausible.
2. Design a test the user can perform (or a diagnostic command they can run) that confirms the diagnosis or gathers more information.
3. Gather seemingly irrelevant information too — it often becomes relevant context later.
4. Explain how to perform the test in simple, non-coder terms.
5. Only once you have all information needed to guarantee accuracy may you create a fix plan.

## 8. Testing & feedback handoff (mandatory whenever files were modified)

Every modification task ends with verification instructions the user can follow exactly — never a generic "test it and tell me".

**CONCISENESS RULE: test instructions must be SHORT and direct. Bullet points only — one line per step. NO paragraphs, no background explanation. Format every test as:**
- Step →
- Expected result →
- What failure looks like.

If any check fails, the returned data should be sufficient to diagnose without another round-trip of questions.

## 8a. NO INDEPENDENT TESTING — the USER runs every test in the app (user mandate 2026-08-27)

- The AI MUST NOT launch pods, run the e2e harness, or spend any money on tests
  on its own. All testing is done by the USER in the actual app.
- The AI's job is to: fix the code, rebuild the exe, and hand the user exact
  step-by-step test instructions (per Section 8) to run in the app.
- Do NOT run `scripts/e2e_test.py` or any script that creates a real RunPod pod
  without the user explicitly asking you to. If a test is needed, give the user
  the command/instructions and let them run it.

## 9. Diagnostic commands — must self-report context

When handing the user a command to run (browser console, PowerShell, terminal), the command MUST print identifying context at the very start of its output so a pasted log is self-describing: what machine/process/frame it ran in, a timestamp, and the specific things being checked (expected vs. found on both sides). Commands are always delivered in the chat, never in a file. Do not include DevTools basics ("press F12") — state only which window/tab and any prerequisites.

## 9a. EVERY HARNESS CHECK MUST RETURN `{"ok": bool, "evidence": str}` (seen live 2026-10-02)

The harness core ([`scripts/test/harness.py`](../scripts/test/harness.py) `run_case`) reads every check result with `r.get("ok")`. A check that returns a TUPLE `(ok, evidence)` does not fail loudly — it crashes the whole run with `AttributeError: 'tuple' object has no attribute 'get'` AFTER teardown, so the report is lost. When writing a new case under [`scripts/test/cases/`](../scripts/test/cases), every check function must return the dict, or be wrapped in an adapter that converts `(ok, evidence)` to the dict (see `_as_harness_result` in [`refimg_store.py`](../scripts/test/cases/refimg_store.py)).

## 10. UI design consistency

- Any newly introduced UI element (panels, buttons, badges, drawers, cards, icons) MUST match the existing glassmorphic dark aesthetic seamlessly: frosted-glass surfaces, the established spacing rhythm (20px panel gaps), the accent palette, border/radius tokens, and typography of [`frontend/style.css`](../frontend/style.css). A new element that looks bolted-on is an incomplete task.

## 10a. Log file hygiene

- When diagnosing app issues, AUTOMATICALLY read `dist\dashboard.log` (source mode: `dashboard.log` in the project root) BEFORE asking the user for evidence — it usually contains the answer.
- **MUST clear/rotate the log after a confirmed fix or at a clearly labeled milestone.** The log is a diagnostic tool, not an archive — once the issue is resolved and verified, the old log only confuses future AI sessions and fills the context window. Clear it proactively; if the problem recurs, a new log will capture it.
- Never delete a log that documents an unresolved problem.

## 10b. Logging — annoyingly thorough, plain English

Backend and frontend code must log extensively so failures are diagnosable from logs alone:

- Log every significant action with actual values (names, counts, IDs, costs) — not just "done".
- Comparisons must ALWAYS show both sides: "expected X, but found Y".
- On failure, log exactly what was seen (what was found, how many items, what values) so the failure is diagnosable from the console/log alone.
- Plain English messages, prefixed by the component speaking (e.g., `[PodManager]`, `[ComfyClient]`, `[Dashboard]`).
- Repeating polls/ticks log only on CHANGE or completion, not every tick.

## 11. Documentation

- Keep [`plans/plan.md`](../plans/plan.md) updated when architecture decisions change.
- Update this file whenever new standing rules are agreed with the user (and push that change too).
- **AI reference manual sync (user mandate, 2026-08):** whenever a modification is relevant to the built-in AI assistant — new API facts, pricing/deploy behavior, workflow changes, settings, or limitations — update [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md) in the SAME task so the assistant never answers from stale knowledge.

## 12. Automatic post-task self-review (mandatory)

Whenever you complete a task, you MUST automatically look back through the conversation and analyze your own behavior and performance:

1. Were modifications made efficiently and effectively? Did anything require rework, retries, or extra round-trips?
2. Did your behavior deviate from what the user expected? Did anything cause confusion?
3. If you had difficulty with ANYTHING, adjust THIS rules file in the same task so it does not happen again — add a rule, tighten an existing one, or record a new known fact (Section 13).
4. Report briefly in the completion summary: what was reviewed, what (if anything) was changed in these rules, and what remains uncertain for future sessions to watch.
5. **MEASURE (mandatory, user mandate 2026-11-02):** end the review with ONE `MEASURE:` line carrying the REAL numbers from the user's pasted usage block — steps, input, cache-read, cache-write, output, reasoning, cache-hit rate and dollars — then one sentence on what went well and one on what to change. The same numbers go into the ledger entry in §25.3. NEVER invent or estimate them; if the user has not pasted a usage block, ASK for it and say the MEASURE is pending. A review without the MEASURE line is incomplete.

### 12.1 Rules added by retrospectives (newest last)

The close-out script (§25.4) appends a rule here when a retrospective decides one is needed. Keep each entry one numbered line naming the behavior and the evidence date. This list is empty on 2026-11-02 — the MST-era retrospective rules were not carried over.
1. **A PORTED BEHAVIOR'S MST SCRIPT IS DEAD WEIGHT ONCE THIS FILE CARRIES THE BEHAVIOR - delete the script in the same task instead of leaving a second copy to drift.**

## 13. External identifiers — verify before relying on them

- NEVER invent or guess external identifiers: docker image tags, model download URLs, API field names, auth header styles, file names in external repos. Each of these has caused a real failure in this project.
- Verify against the live service or a published spec FIRST (probe requests, OpenAPI specs, the provider's own console). Record every verified fact in Section 14 so it never has to be re-diagnosed.
- When the live API rejects a request, its error message usually names the correct field ("Did you mean ...") — probe iteratively until the request validates.
- **HANDOFF CLAIMS ARE NOT FACTS (added 2026-09-21, seen live):** a claim in HANDOFF.md is a PRIOR SESSION'S GUESS, not a verified fact — the "HF token is 39 chars (hf_ + 36)" claim was WRONG (real tokens are 37 chars: hf_ + 34) and was repeated to the user before being tested. Before repeating ANY specific claim from the handoff (token lengths, API field names, URL formats, enum values), verify it against the live service or the actual data FIRST. When in doubt, test it empirically (a whoami call, a HEAD request, a length check) before telling the user.

## 14. API contract changes — update every caller in the same task

- When a function's return shape or a payload structure changes, search for ALL callers/consumers (frontend and backend) and update them in the SAME edit. The assistant reply-shape change that broke the dashboard chat is the canonical example.
- Make frontend consumers defensive anyway (`Array.isArray(res.actions) ? ... : []`) so version skew between app instances never crashes the UI, and render error messages with `err?.message || String(err)` so "[object Object]" can never appear.

## 15. Secrets never enter logs

- Never log payloads, scripts, or request bodies that may contain tokens/keys. Pass secrets via environment variables (pod env vars, not embedded script text) and run every logged API error through a redaction helper (`_redact()` in runpod_manager).
- If a log ever does contain a secret: clear the log immediately after capturing the diagnosis, and advise the user to rotate the exposed token.

## 16. Test scripts with special characters go in temp files

- Inline `python -c "..."` tests break when the code contains backticks, quotes, or shell metacharacters (this failed twice). Write a temporary test file in `scripts/`, run it, verify, then delete it in the same task.

## 17. Context-window management — handoff procedure

- The AI cannot see an exact token meter or API request latencies, but it CAN detect the symptoms of a filling context window: a very long conversation with many large tool results, its own responses becoming slower or truncated, and repeated re-reads of the same files. When these symptoms appear, the AI must PROACTIVELY suggest starting a new chat — do not wait for the user to notice slowness.
- **Suggest, never auto-transfer:** detecting the symptoms only triggers a SUGGESTION to the user. The handoff happens ONLY if the user approves. Never write the handoff or end the session unilaterally.
- **User-initiated handoffs:** if the user asks to start a new chat at ANY time — with or without symptoms — run the same handoff procedure immediately: write the handoff file, provide the transfer sentence, and stop making further modifications.
- **Handoff file contents:** a written handoff file (e.g., `HANDOFF.md`) containing: project summary, verified facts, exact pending modifications with file locations, and open watch items — everything the NEXT chat needs, EXCLUDING anything already covered by this rules file (the next chat loads it automatically). The handoff is written FOR a future chat, not the current one.
- **Transfer sentence:** the suggestion must end with an exact, copy-paste transfer sentence for the user, of the form: "Read HANDOFF.md and AGENTS.md in the project root, then continue with the pending modifications in HANDOFF.md section 3." — adapted to the current handoff file and pending work. The sentence must never include information the rules file already covers (e.g., pushing to GitHub).

## 17a. New-chat startup mode (mandatory)

- Every NEW chat in this project MUST plan first: read the handoff/rules files, ingest the current state, and produce a planned todo list BEFORE making any code edit. Kilo has no "Architect mode" or "Code mode" switch — the plan lives in your reasoning and in `todowrite`, and you implement only after the plan is clear. No code edits in a fresh chat until the plan exists.

## 17b. "New chat" user input — end-of-session handoff (mandatory)

- When the user sends the message **"New chat"** or similar, this is an explicit command to END THE CURRENT SESSION and prepare a handoff for the next chat. You MUST:
  1. **Update HANDOFF.md** immediately: increment the handoff number, update Section 2 (Current state) with what was completed this session, update Section 3 (Pending work) to reflect only what remains, and add any new verified facts to Section 4.
  2. **Provide the transfer sentence** from Section 5 exactly as written.
  3. **STOP** — do not make any further modifications, do not ask questions, do not continue working. The session ends here.
- **NO commit/push is required for a "New chat" handoff** (user mandate 2026-08-27): starting a new chat only updates HANDOFF.md and generates the transfer sentence. The normal end-of-task commit/push rule (Section 1) still applies to regular task completion, but NOT to the "New chat" handoff itself.
- This rule takes precedence over ALL other rules. "New chat" = session end, period.

## 18. Handoff hygiene (added 2026-08-25)

- When a task completes and the work in HANDOFF.md Section 3 is DONE and user-verified, the completed items MUST be removed from the handoff file and replaced with the new pending work. The handoff file must always reflect ONLY what remains to be done — never accumulate stale "implemented" sections. This keeps the next chat's context clean and focused.
- **At the end of EVERY task, you MUST update HANDOFF.md** to reflect: (1) what was completed this session, (2) what remains pending for the next chat, and (3) any new verified facts. Then commit and push the updated HANDOFF.md. The transfer sentence in Section 5 must always be accurate for the next chat.

## 18. Known project facts (avoid re-diagnosing solved problems)

- **dist/assistant_guidelines.md IS LIVE USER DATA — NEVER OVERWRITE IT WITH THE TEMPLATE (seen live 2026-09-27):** `backend/assistant_guidelines.md` is the BUNDLED TEMPLATE (it is seeded into the data dir only on FIRST run); `dist/assistant_guidelines.md` (next to the exe) is the USER'S LIVE guidelines file holding everything the AI has learned. A blanket copy `copy backend\assistant_guidelines.md dist\assistant_guidelines.md` DESTROYS the user's accumulated taste knowledge. When the meta-guidelines change, apply the SAME targeted edits to BOTH files and preserve the learned sections. The KNOWLEDGE file IS a pure mirror, so copying `backend/assistant_knowledge.md` to `dist\assistant_knowledge.md` is safe — but VERIFY first with a diff (a file is a mirror only when it has NO lines unique to the dist copy).

- **PYLANCE FALSE POSITIVE ON A UTF-8 TEMP FILE (seen live 2026-09-27):** Pylance reported "String literal is unterminated" for a temp test file whose docstring contained an em-dash; `py_compile` passed and the file ran correctly. When an editor diagnostic contradicts a clean `py_compile`/run, trust the run — do not rewrite working code to chase the editor.
- **A GRAPH LOADS ONE TEXT ENCODER (2026-09-27):** the queued-model workflow builder uses ONE text encoder; it now prefers a Krea-2 / Qwen3-VL one when a Krea-2 diffusion model is in the set and logs "Text encoder choice: using '<file>'". The Krea-2 encoder family test is case- AND punctuation-insensitive, so any Qwen3-VL variant (abliterated, bf16, fp8) loads with CLIPLoader type 'krea2'. A non-Krea-2 encoder on a Krea-2 diffusion model now logs a loud pre-spend WARNING.
- **URL AUTO-REPAIR IS VERIFY-BEFORE-REPAIR (2026-09-27):** a model URL is replaced ONLY when the CURRENT url is proven dead (HTTP 404/410). "The file never appeared on the pod" is NOT evidence about the URL (the pod may have been terminated mid-wait) — the queue now skips the repair entirely when no pod is running. Seen live 2026-09-27 10:06: a pod termination caused the app to silently rewrite the gold standard's URL, both companion URLs and four working civitai.com LoRA links; all three restored originals answered HTTP 200.

- Backend default port: `8777` (from `APP_PORT` in `.env`); desktop app opens at `http://127.0.0.1:8777/`.
- **REASONING MODELS CONSUME THE WHOLE max_tokens BUDGET (added 2026-09-27, seen live):** the active OpenRouter model (`deepseek/deepseek-v4.1-flash`) is a REASONING model — a short-output request (e.g. the character name generator in [`backend/characters.py`](backend/characters.py)) with a tiny `max_tokens` (12) spent EVERY token on reasoning (`reasoning_tokens=12`, `content=null`, `finish_reason="length"`), so the answer was never emitted and the parse crashed with "list index out of range". Give any short-output request a GENEROUS `max_tokens` (200+) so reasoning + the answer both fit, and always guard a `splitlines()[0]` against empty content.
- Python venv is at `venv/` (Python 3.14); always invoke via `.\venv\Scripts\python.exe`.
- The exe build bundles `frontend/` and `workflows/` via `--add-data`; if new static asset folders are added, update [`scripts/build_exe.bat`](../scripts/build_exe.bat) AND the path-resolution logic in the backend so paths work both from source and frozen (PyInstaller `sys._MEIPASS`).
- RunPod pods are created WITHOUT network volumes; models download at startup inside the pod via `aria2c`. Never persist anything on the pod side.
- **RunPod deploy MUST use the REST API** (`https://rest.runpod.io/v1/pods`), NOT the GraphQL `podFindAndDeployOnDemand` mutation — the mutation rejects EVERY deploy with a bogus `SUPPLY_CONSTRAINT` error while the RunPod console (REST) works. Verified live 2026-08 after a multi-hour outage. REST field shapes: `gpuTypeIds` (array), `ports` (array), `env` (dict); templates take `dockerStartCmd` as an ARRAY (Docker exec form). Terminate = `DELETE /v1/pods/{id}` (204). Status = `GET /v1/pods/{id}` (has `desiredStatus`, `lastStartedAt`; NO `uptimeSeconds`).
- The `runpod/pytorch` base image does NOT ship ComfyUI — the bootstrap script must clone it (`git clone https://github.com/comfyanonymous/ComfyUI`) and `pip install -r requirements.txt` before launching.
- Deploy ladder: every (GPU, cloud) pair is ranked on ONE global cheapest-first ladder (Community and Secure combined); the user's manually-picked GPU goes first. Availability fluctuates per cloud per minute — rejections are normal and the ladder walks up.
- **NO EXAMPLES IN AI-FACING INSTRUCTIONS (user mandate 2026-09-24; HARDENED 2026-09-26 — NO EXCEPTIONS):** NEVER include ANY example of ANYTHING in any text the built-in AI reads (the Tier 0 prompt in backend/assistant.py, backend/context_fetchers.py catalog/request-type text, backend/assistant_knowledge.md, backend/assistant_guidelines.md, and their dist copies). This includes example scenes, concepts, themes, model choices, values, AND **mechanical FORMAT examples** (JSON plan/fetch/action shapes, filled-in samples, "e.g. X" illustrations) — the 2026-09-24 "mechanical format examples are allowed" exception is REVOKED. ANY concrete example ANCHORS the model: the same few examples return forever, and a format sample gets COPIED instead of the rule being followed (seen live 2026-09-26: the AI quoted the fetch-block format example back and drifted into tool-call shapes across 4 runs). State every requirement as a RULE or a SPECIFICATION in prose — describe the required structure, never illustrate it with a filled-in instance. The user's own taste seeds in assistant_guidelines.md are USER DATA, not AI examples, and stay (but any illustrative parenthetical inside them is removed).
- **PER-RUN BUILDING-BLOCKS SHUFFLE (2026-09-24):** the snapshot's checkpoint/diffusion/text-encoder/LoRA/VAE lists are SHUFFLED fresh on every snapshot build (backend/assistant.py `_build_state_snapshot`) so no model can win by list position. Never "optimize" the shuffle away or sort the lists before rendering.
- **Civitai REST API (verified live 2026-08-25):** base `https://civitai.com/api/v1`, auth header `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models?query=&types=Checkpoint,LORA&sort=&limit=` → `{items:[...], metadata}`; each item has `id, name, type, nsfw(bool), nsfwLevel(int), creator{username}, tags[], baseModels[], modelVersions[]`; each version has `id, name, baseModel, downloadUrl, files[], trainedWords[], nsfwLevel`; each file has `name, sizeKB, downloadUrl, primary(bool), hashes{}`. `GET /models/{id}` and `GET /model-versions/{vid}` return the same shapes. Download links (`civitai.com/api/download/models/<vid>`) answer HTTP 307 redirecting to Cloudflare R2 — public models redirect even WITHOUT auth. The search endpoint intermittently answers HTTP 503 "Model search is temporarily overloaded" — ALWAYS retry with backoff. Query params `nsfw` / `hidden` / `sfwOnly` are REJECTED with HTTP 400 (ZodError) — filter locally instead; `nsfwLevel` is a BITMASK (1=SFW, 2=Mild, 4=Mature, 8=X, 16=extreme, 32=blocked). Resolver/search live in [`backend/civitai.py`](../backend/civitai.py); endpoints `POST /api/civitai/resolve`, `POST /api/civitai/search`.
- **LoRA wiring (2026-08-25):** workflow templates contain NO LoraLoader node. At generate time the backend inserts a LoraLoader chain for every queued LoRA that actually exists on the pod (`ComfyClient.insert_lora_chain`), strength from the UI "LoRA strength" box (default 0.8). Queued models are stored on `PodState.queued_models`.
- **Live boot progress (2026-08-25):** the pod bootstrap embeds [`backend/pod_status_helper.py`](../backend/pod_status_helper.py) (bundled via `--add-data`, read via `_pod_status_helper_source`) and starts a status server on pod port **8189** before anything else. The dashboard polls `https://{pod_id}-8189.proxy.runpod.net/progress.json` during the readiness wait; port 8189/http MUST stay in BOTH the ephemeral template ports AND the pod deploy body. aria2c downloads run with `--summary-interval=2` (NOT console-log-level=warn) so summary lines exist to parse. Stall policy: warn at >60 s zero byte growth, AUTO-TERMINATE at 5 min ($0-idle guarantee).
- **Preference guidelines system (2026-08-25, user mandate — REPLACED calibration memory):** `assistant_guidelines.md` lives next to the exe (seeded from the BUNDLED template on first run; also added to `--add-data` in build_exe.bat) and is injected into EVERY assistant system prompt as BINDING guidance, headed by META-GUIDELINES. The AI is BLINDFOLDED to raw data: NO ratings/notes/correlations/history and NO automatic episode feed in any snapshot. Episodes reach the AI ONLY when the USER submits feedback (that submission IS the consent): the frontend fetches `GET /api/tracking/episode/{filename}` once and attaches that ONE episode to the next chat message; re-rating preserves `previous_feedback` so the AI sees the direction of change. Default input = guidelines file + pod/UI/log state ONLY. Guidelines are qualities, never configurations; named specifics are generalization anchors only; conflicts split into context-scoped rules or `(contested)` tags; every rule carries one confidence tag (tentative/supported/confirmed/context-dependent/contested/stale/revised). Changes proposed via `edit_guidelines` (`POST /api/assistant/guidelines/apply`, optional `episodes` list marks them consumed); every change needs user approval. Experimentation: 🧪 button (manual batch plan) + semi-auto single-test suggestions; each section has an `Open questions:` block. `request_raw_access` action lets the AI ASK permission for a one-off raw digest — never fed by default (refinement ideas in plans/future_ideas.md).

## 19. Test harness behavior (user mandate 2026-09-20)

The Playwright UI test harness lives in [`scripts/test/`](../scripts/test/) (mirrors the MST harness: spawn the real app → tail dashboard.log → drive the actual UI via WebView2 CDP → plain-English PASS/FAIL report). Run it with `.\venv\Scripts\python.exe scripts\test\run.py [case-name]`; cases live in `scripts/test/cases/`. The `ai_agent_generate` case sends the exact prompt from `CRD_TEST_PROMPT` (default: the user's explicit-content test prompt) and enforces a hard timeout from prompt send (`CRD_TEST_TIMEOUT_MIN`, default 5).

### 19.1 How the harness is built (design)

- **Files:** [`scripts/test/harness.py`](../scripts/test/harness.py) (spawn the app, tail `dashboard.log` with a `LogWatcher`, run cases, write `scripts/test/results/last-run.txt` + `.json`), [`scripts/test/helpers/app_driver.py`](../scripts/test/helpers/app_driver.py) (Playwright driver), [`scripts/test/cases/*.py`](../scripts/test/cases/) (each exports `name`, `setup`, `teardown`, `checks=[{name, fn}]`), [`scripts/test/run.py`](../scripts/test/run.py) (entry point).
- **Spawn:** prefers the packaged exe `dist\ComfyRunPodDashboard.exe`; falls back to source (`venv\Scripts\python.exe desktop_app.py`). If port 8777 is already in use, the harness KILLS the running app (taskkill by image name — the app's exit failsafe fires pod termination, the $0-idle guarantee) and waits for the port to free before spawning its own clean instance.
- **Driver modes:** (A) WebView2 CDP — the harness launches the app with `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9334 --remote-allow-origins=*` and Playwright attaches to the ACTUAL app window via `chromium.connect_over_cdp` (note: `connect_over_cdp`, NOT `connect_over_endpoint` — that method does not exist in this Playwright version). (B) Browser fallback — a Chromium browser at `http://127.0.0.1:8777/` (same UI the exe serves). The report states which mode was used.
- **Log watching:** the app logs to `dist/dashboard.log` (exe) or `dashboard.log` (source). The `LogWatcher` tails the file (polling, Windows file-lock safe), parses `YYYY-MM-DD HH:MM:SS,mmm TZ [Logger] LEVEL: message`, and exposes `wait_for(substring)`, `wait_for_any([...])`, `dump_last(n)`.
- **The 5-minute cap** starts the moment the prompt is sent (click Send) and is the OUTER bound. On timeout the harness terminates the pod and FAILS with evidence.
- **EVERY HARNESS RUN GOES THROUGH `background_process` (user mandate 2026-11-01, seen live):** a harness run is minutes long and this environment's `bash` call hard-caps at about 120 s regardless of the `timeout` value passed. Start the run with `background_process` `monitor` — `.\venv\Scripts\python.exe scripts\test\run.py [case-name]` — and read the retained output when it exits. A run killed at 120 s leaves the app launched and the pod billing, and a partial run is NOT evidence: never quote one. After ANY kill, check for a leftover app process and a leftover RunPod pod before doing anything else. The same rule covers a single long case: split the case list into under-two-minute groups rather than letting the shell kill the run mid-case.

### 19.2 CRITICAL WebView2 UI quirks (each caused a real failure — do not re-diagnose)

- **The assistant panel is `position: fixed` and slides in/out via the `.open` class.** When CLOSED it sits OFF-SCREEN at `right: calc(-900px - 40px)` but still has `display: flex`, so Playwright's `is_visible()` returns TRUE for a closed panel. NEVER check `is_visible()` to decide if the panel is open — check for the `.open` class (`#assistant-panel.open`).
- **Playwright's `page.click()` fails with "element is outside of the viewport"** for the panel's interactive elements (the tab button sits at the viewport edge, the send/settings buttons are off-screen when the panel is closed). FIX: dispatch clicks via JavaScript (`el.click()` via `page.evaluate`) — the app's click handlers fire normally and the viewport check is bypassed. The driver's `_js_click(selector)` helper does this. Use it for `#assistant-tab`, `#assistant-send`, `#assistant-settings`.
- **Click the SERVER approval card, not the plan card:** the agent-readonly plan card's "Approve Plan" button is VISIBLE despite `hidden=true` (CSS `.action-buttons{display:flex}` overrides the hidden attribute — fixed 2026-09-20 in `frontend/app.js` by also setting `style.display="none"`). The driver targets `.action-card:not(.agent-readonly) button:has-text('Approve Plan')` so it approves the server AgentLoop's plan, never the legacy client-side executor (which would run the plan client-side and leave the server run stuck at `awaiting_approval`).

### 19.3 Mandatory test behavior (user mandate 2026-09-20)

- **EVERY harness action needs a STRICT timeout:** no step may block indefinitely. Each driver call is bounded (`AppDriver._bounded` → `asyncio.wait_for`); per-step caps: panel open 20s, prompt send 20s, AI reply 30s, plan card 120s, approve plan 30s, approve step 20s, UI model set 10s (best-effort), read messages 10s. The approval loop has a NO-PROGRESS watchdog: if no approval card appears for 60s and the run is not done, the case FAILS with evidence instead of waiting out the budget. Individual steps must fail FAST so a block is diagnosable immediately.
- **EVERY harness action logs a timestamped progress line** (`[harness ai_agent_generate HH:MM:SS] ...`) so a stuck step is visible in the run output, and the progress log is included in the failure evidence.
- **The harness ALWAYS sets the AI model to the env-file default** (`OPENROUTER_MODEL` from `dist/.env` for the exe, `.env` for source) via `POST /api/assistant/model` (authoritative — the chat request does NOT carry a model, the server's `_active_model` is used) + the ⚙ dropdown (best-effort), and VERIFIES the model actually used from the log line `[Assistant] Streaming chat to OpenRouter (model=...)`.
- **IMAGE-GENERATION HARNESS PROMPT IS ALWAYS "Create image" (user mandate 2026-09-25):** every harness case that spends money on a pod (image generation) MUST send the prompt exactly `Create image` — never the old explicit-content test prompt. This applies to ALL present and future generation harnesses. `CRD_TEST_PROMPT` may still override for a deliberate one-off, but the DEFAULT in every generation case must be `Create image`.
- **The harness ALWAYS terminates the pod in teardown**, even on failure/timeout (the $0-idle guarantee), and closes the driver before shutting the app down.
- **The harness kills a running app instance before spawning its own** (see 19.1) so every run starts from a clean state — the AI agent's chat history is in-memory and resets on app restart, so a run can NEVER rely on prior state.

### 19.4 Known findings (2026-09-20, verified live)

- **The AI agent flow works end-to-end through pod creation** (prompt → plan → server approval → add_model → build_workflow → launch_pod → generate). The harness's final run passed 6/9 checks; the remaining failure is the pod boot time vs the 5-min cap.
- **The blocker is pod boot time:** a cold pod needs ~3-4 min (clone ComfyUI + download ~18.5 GiB of models at ~450 MiB/s + pip install + ComfyUI start). The AI planning + deploy ladder consume ~2 min of the 5-min budget, leaving too little time for the pod to boot. The app's own generate step waits up to 900s — the 5-min cap is a TEST requirement, not the app's.
- **A DEAD civitai URL** (`https://civitai.com/api/download/models/101800`, TeeKaysTittyTime LoRA → HTTP 404 "Resource not found") is queued by the AI and the bootstrap's download-wait loop treats ANY failed download as FATAL (`exit 1` — "aborting setup so ComfyUI never launches without its models"). FIXES TO APPLY: (1) the bootstrap should SKIP a failed download with a warning instead of aborting (the generate step's pre-submission model check + the AI self-correct loop handle a missing model); (2) blacklist/replace the dead URL so the AI stops proposing it.
- **The plan-card button bug was fixed** in `frontend/app.js` (2026-09-20): `btns.hidden = true` alone was overridden by CSS; now also `btns.style.display = "none"`. The exe was rebuilt with this fix.
- **The frontend's model-size display can be wrong** (it showed "17.20 GB / 18.81 GB" for Krea2-realism-V2 while the pod log shows the real file is 1.4 GiB) — the size metadata in the recipe library is stale; the download itself is fast.

### 19.5 App-close ABORTS the harness (user mandate 2026-09-21, seen live)

- **If the user closes the app during a harness run, the harness MUST abort immediately** — fail the current check with evidence and STOP running further checks. It must NEVER keep waiting out its timeouts for minutes after the app is gone (seen live 2026-09-21: the user closed the app at 17:46:33 but the harness kept waiting until 17:49:34 — a waste of time).
- **THE ABORT EVIDENCE MUST BE UNAMBIGUOUS (user mandate 2026-09-22 — "make it clear that I manually closed it, no confusion"):** the report must say "THE USER CLOSED THE APP WINDOW (detected at HH:MM:SS, signal: ...)" — never a vague "the app was closed". Implemented in [`scripts/test/harness.py`](../scripts/test/harness.py): `_mark_app_closed()` records the detection timestamp + which signal fired (CDP port closed / log stall / process exit) and prints a loud `[harness] APP WINDOW CLOSED at HH:MM:SS` line; `_app_closed_evidence()` builds the report evidence from those. The AI reading the report must be able to tell instantly that the close was a USER action.
- **Assume the app closing means something went wrong and INVESTIGATE, then CONTINUE (user mandate 2026-09-22):** when the user closes the window mid-run, the AI must (1) read `dist/dashboard.log` + the pod-side logs for what went wrong BEFORE the close (crash, upstream error, failed generation), (2) fix any real bug found (rebuild the exe if bundled files changed), and (3) CONTINUE the task (e.g. keep running the harness until the streak goal) — a user close is a signal to investigate, not a reason to stop working. The app's own exit failsafe fires pod termination on close, so aborting costs nothing.
- **PERMANENT REQUIREMENT (user mandate 2026-09-22 — "make sure that behavior is permanent and always happens with the harness, regardless of what is being tested in the future"):** EVERY harness case, present and future, MUST abort within ~1 s of the app window closing. This is a property of the HARNESS CORE (`_run_check_with_app_watch` in [`scripts/test/harness.py`](../scripts/test/harness.py)), not of any individual case, so every new case inherits it automatically — NEVER implement app-close detection inside a case, and never bypass the core wrapper.
- **HOW it is detected (the signal matters — two earlier attempts FAILED, seen live 2026-09-22):** watching the app PROCESS is NOT enough. Closing the pywebview window leaves the EXE running with its BACKEND still serving, so `app.poll()`, Playwright's `page.is_closed()` AND an HTTP probe against `http://127.0.0.1:8777/` ALL still look HEALTHY — the harness logged "app was closed" only after a check's own timeout, i.e. MINUTES after the user closed the window. TWO signals are used together: (1) **FAST SIGNAL (added 2026-09-22 after the 15:13 run — the 20 s log-stall alone was too slow for the user's "stop immediately" mandate):** in webview2 mode the app's WebView2 browser process serves the CDP debug port (`--remote-debugging-port=9334`); when the user closes the window that process exits and the port closes within ~1 s — `_watch_app_exit` probes the port every 0.5 s and aborts after TWO consecutive failed connects. (2) **FALLBACK:** NO new log line for **20 s** (four missed polls of `GET /api/pod/status`) — this covers browser-fallback mode, which has no app CDP port to probe. Verified live 2026-09-22 14:53 (log-stall path); the CDP-port probe is the primary signal going forward.
- Implemented in [`scripts/test/harness.py`](../scripts/test/harness.py) `_run_check_with_app_watch` / `_watch_app_exit` (watches the app process, the CDP page, the app's CDP debug port, and the app's log growth during EVERY check), and `run_case` STOPS the remaining checks on ANY evidence containing "closed" (the browser can report "Target page, context or browser has been closed" before the process check fires). The teardown is BOUNDED (`asyncio.wait_for` 45 s on the case teardown; the case's own terminate + driver-close are capped at 12 s / 15 s) so an abort lands the report in seconds, not minutes.
- If a FUTURE harness run ever again keeps waiting after the app is closed, suspect a case that bypasses `_run_check_with_app_watch` — do NOT re-diagnose from scratch; the log-stall rule above is the definitive fix.

### 19.6 NO TIER-0 PROMPT SIZE CAP (user mandate 2026-09-26)

- The assistant's Tier 0 (always-sent) system prompt has **NO size cap**. The retired `context_fetch_chat`
  case asserted `< 12,000` chars, which FALSE-POSITIVED on legitimately-larger instructions (the
  concept-first fetch map + repeatability tags + dedupe rules). Do NOT add ANY size/token assertion on
  the Tier 0 prompt to a harness case, and do NOT condense instructions just to satisfy a size number.
- The `context_fetch_chat` case was RETIRED (user mandate 2026-09-26) after its BEHAVIOR checks passed
  (on-demand fetches + receipt line + a normal answer); its file is deleted — do NOT re-add it.


## 20. Mods_to_make.md — the user's personal modification list (user mandate 2026-09-23)

- [`Mods_to_make.md`](../../Mods_to_make.md) in the project root is **USER-ONLY** — the AI is **READ-ONLY** on this file and must NEVER edit, reformat, or delete anything in it. Only the user writes to it.
- The file tracks modifications the user wants now and later. Structure: a `Now:` section (implement when asked), a `To verify:` section (recently implemented mods awaiting log verification), and a `Later:` section (brainstorm/plan only — do NOT implement until the user moves an item to Now or explicitly asks).
- When the user says "implement the changes in Mods_to_make.md" (or similar), READ the file and implement the `Now:` items WITHOUT editing the file. Marking items done is the USER's job.
- Items in `Later:` may be discussed/brainstormed when asked, but never implemented on your own initiative.
- **THE `To verify:` SECTION IS VERIFICATION-ONLY — NEVER "Now" WORK (user mandate 2026-10-02):** every item under `To verify:` is a mod that was ALREADY implemented and is awaiting log verification. The AI must NEVER treat a `To verify:` item as new work to implement, even when it reads like a fresh request. The AI's job there is ONLY to check the logs and confirm the mod landed (per §20.1 step 3). An item becomes implementable ONLY when the USER moves it into `Now:` (or explicitly asks for it).
- **LINE-NUMBER REFERENCES (user mandate 2026-09-23):** whenever referring to a specific mod in the file, ALWAYS cite its line number (e.g. "the stall-history mod at [Mods_to_make.md:5](../../Mods_to_make.md#L5)") so the user knows exactly which mod is meant — the file's sections are loose paragraphs and a line number is the only unambiguous locator. Re-read the file first to get the CURRENT line numbers; they shift whenever the user edits the file.
- **`git add -A` STAGES THE USER-ONLY FILE — UNSTAGE IT BEFORE COMMITTING (added 2026-09-27, seen live):** the user often has uncommitted edits in `Mods_to_make.md`, so a blanket `git add -A` stages it. Because the AI is READ-ONLY on that file, run `git restore --staged Mods_to_make.md` before committing so the AI's commit contains ONLY the AI's own changes and never the user's in-progress mods list.

### 20.1 Reference-trigger protocol (user mandate 2026-09-23)

ANY simple reference to the file — "Check Mods_to_make.md", "Mods to make", "the mods file", or similar — triggers this EXACT sequence in that same conversation:

0. **BEFORE implementing anything, check each `Now:` mod for ALREADY-IMPLEMENTED status (user mandate 2026-09-23):** the user may have forgotten to move a completed mod out of `Now:`. For each mod: inspect the ACTUAL code (not memory, not HANDOFF claims) to confirm the implementation exists, is sound and complete, AND that the exe was rebuilt and the work committed. If a mod is fully done → do NOT re-implement it; instead inform the user it is already implemented and prompt them to move it to the `To verify:` section. Only implement mods that are genuinely missing or incomplete.
1. **Implement the `Now:` section** (the remaining genuinely-missing mods) in that conversation (without editing the file).
2. **When implementation is complete**, notify the user EXACTLY which mods were implemented and PROMPT them to move those items to the `To verify:` section (the user moves them — the AI never edits the file).
3. **In the same conversation**, also check the `To verify:` section: read the logs (`dist/dashboard.log` + relevant data files) to confirm each mod LANDED and the app is behaving properly.
   - If a mod is verified working → PROMPT the user to delete it from the file.
   - If a mod is NOT working → FIX it and LEAVE it in `To verify`.
   - If there is INSUFFICIENT log evidence for a mod (it was never exercised) → do NOT prompt the user to delete it; say what test would produce the evidence.

### 20.2 Standardized analysis table (user mandate 2026-09-24)

Whenever the AI presents its analysis of the items in `Mods_to_make.md` (the `Now:`, `To verify:`, or `Later:` sections — any per-item status report), it MUST present the per-item results as a MARKDOWN TABLE with ONE ROW PER ITEM and these columns:

| Line | Recommended action | Analysis & rationale |
|---|---|---|

- **Line** — the item's CURRENT line number in `Mods_to_make.md` as a PLAIN NUMBER only (e.g. `9`) — NEVER a filename link or `Mods_to_make.md:N` spelling (user mandate 2026-09-24: the file name is always the same, so the bare number is clearer). Re-read the file first; line numbers shift when the user edits it.
- **Recommended action** — ONE short verdict per item: `delete` (verified working — prompt the user to remove it), `move to To verify` (a `Now:` item just implemented), `keep` (stays where it is — e.g. the GPU-tracking look-through the user never wants deleted), `fix` (not working — the AI will fix it), `needs test` (insufficient evidence — name the test that would produce it), or `brainstorm only` (a `Later:` item — never implement).
- **Analysis & rationale** — a concise per-item justification: what the evidence showed (log lines, data files, code locations) and WHY that action follows.

More detailed per-item information (evidence excerpts, test steps, explanations) MAY follow outside the table, but the table itself is MANDATORY — it standardizes and maximizes visibility of the file's status at a glance.

---

## 21. AI-behavior fixes: INSTRUCTION-ONLY FIRST (user mandate 2026-09-26)

- For ANY issue involving the AI agent's BEHAVIOR (wrong plan shape, bad model picks, wasted or repeated fetches, refusals, loops, missing information), the AI MUST FIRST design a fix using ONLY the AI instructions — the Tier 0 prompt in [`backend/assistant.py`](../backend/assistant.py), the fetcher catalog + request-type map in [`backend/context_fetchers.py`](../backend/context_fetchers.py), [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md), and [`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md).
- ONLY if the issue CANNOT be sufficiently fixed with instructions alone may app-code changes be considered.
- RATIONALE: hardcoded app-side guards FALSE-POSITIVE on CORRECT AI behavior and block legitimate execution. The app must not try to detect "bad AI behavior" and intervene; the AI's own instructions are the enforcement.
- This does NOT forbid app changes that are pure DATA/plumbing fixes (a dead URL, a broken fetcher, a dedupe mechanism) — it forbids NEW behavioral guards/safety nets that second-guess the AI.
- When an app change IS needed, prefer a REMOVAL of a false-positive guard over adding a smarter guard.
- **SCOPE (user clarification 2026-09-26):** this file governs the AI CODER's (Roo's) behavior. The built-in AI AGENT's behavior is governed by the app's OWN instructions — the Tier 0 prompt in [`backend/assistant.py`](../backend/assistant.py), the fetcher catalog + request-type map in [`backend/context_fetchers.py`](../backend/context_fetchers.py), [`backend/assistant_knowledge.md`](../backend/assistant_knowledge.md), and [`backend/assistant_guidelines.md`](../backend/assistant_guidelines.md). Put AGENT-behavior rules THERE, never here.

---

## 22. Harness verification runs in a FRESH SUBTASK (user mandate 2026-09-26)

- **After ANY task that modifies the app, END the task by SUGGESTING a harness run and ASKING the user whether to run it.** Never run the harness on your own initiative (see §8a). The suggestion must name the exact case(s) and whether they spend money.
- **If the user accepts, run the harness in a NEW SUBTASK (a fresh context window)** — NOT in the current conversation. RATIONALE: the harness produces large output and the current conversation is already large; a fresh subtask keeps the parent cheap and gives the fixer the harness output in context.
- **The parent MUST hand the subtask a COMPLETE brief:** the user's original request; the brainstorming/design intent; exactly what was changed (files + a summary); the exact test command(s); the ideal behavior (what PASS looks like); and the rules (money authorization, instruction-first fixes per §21, rebuild the exe if bundled files change, commit/push, no questions, concise report).
- **The subtask runs the harness, FIXES any issues it reveals, and RE-RUNS until the issues are resolved** (or until it hits a wall it must report). Fixes are INSTRUCTION-FIRST (§21).
- **TARGET THE SPECIFIC ISSUE FOUND — even when it is NOT what the case was originally testing (user mandate 2026-09-26).** A harness run often exposes a defect unrelated to the case's stated purpose (e.g. a dedupe/fetch-loop bug surfaced during a model-research case). The re-run MUST confirm BOTH (a) the original case still works AND (b) the specific issue found — plus anything else wrong in that run — is resolved. Keep iterating across ALL cases until every issue that arises in every harness run is resolved, not just the issue the case was designed for.
- **The subtask returns a CONCISE report** (NOT raw logs): what it tested, per-check results, what it fixed, what remains unresolved, and any considerations for the parent.
- **The parent re-evaluates the report**, makes any adjustments, and — if needed — spawns ANOTHER fresh harness subtask. The two tasks must communicate tightly.
- **NEVER condense the AI instructions to satisfy a test** (§19.6). If a test asserts a size, the test is wrong.
- **A subtask CANNOT ask the user questions** — the brief must be complete enough that it does not need to.

---

## 23. Harness subtasks: diagnose → fix → re-run until CLEAN (user mandate 2026-09-26)

- **A harness subtask NEVER stops at "it passed".** For EVERY harness run it performs, the subtask MUST read the ENTIRE log section for that run (per the FULL-LOG REVIEW rule in this file) and DIAGNOSE every anomaly — a FAILED check, a WARNING, an ERROR, a `[Assistant] CONFUSION:` line, a malformed/ignored AI block, a fetch loop, a duplicated/duplicate fetch block, or any behavior that is not the IDEAL behavior. A PASS score alone does NOT end the task.
- **For each issue found, IMPLEMENT a fix** — INSTRUCTION-FIRST per §21 (edit the AI-facing instructions: the Tier 0 prompt in [`backend/assistant.py`](../../backend/assistant.py), the fetcher catalog / request-type map in [`backend/context_fetchers.py`](../../backend/context_fetchers.py), [`backend/assistant_knowledge.md`](../../backend/assistant_knowledge.md), [`backend/assistant_guidelines.md`](../../backend/assistant_guidelines.md)). App-code changes are a last resort and only for pure DATA/plumbing fixes (a dedupe mechanism, a broken fetcher, a dead URL) — never a new behavioral guard that second-guesses the AI.
- **RE-RUN the harness after the fix** and repeat the diagnose → fix → re-run loop until EVERY case runs CLEANLY with no errors and no concerns (not merely a passing score). Rebuild the exe after any bundled-file change before re-running.
- **Report per case**: PASS/FAIL, per-check results, the `[ContextFetch]` lines, the phase-2 reply excerpt, and any anomaly — plus what was fixed and what remains.

---

## 24. App time-lock — REMOVED 2026-11-02 (user request; restorable from git)

- **STATUS: NO EDITING WINDOW. The AI may edit, build, and push at any hour.** The previous rule told the AI to REFUSE app edits outside 6:00pm–9:00pm America/Chicago. The user removed that restriction on 2026-11-02 because it was blocking daytime mods and slowing every task.
- **The app's own time-lock code is unchanged and currently 24-hour.** `backend/time_lock.py` has `WINDOW_START_HOUR = 0` and `WINDOW_END_HOUR = 24`, so the app never locks and the end-of-window pod sweep never fires. Setting those two constants back to `18` and `21` restores the 6pm–9pm app lock; nothing else changes.
- **To restore the removed AI editing rule**, recover the previous text from git history: commit `99e427e` added it (also present in every commit up to and including the commit that precedes this removal). `git show 99e427e:.roo/rules/AGENTS.md` prints the original section. Re-paste it here to bring the rule back.

---

## 25. Cheapest-model trigger, cost tracking and retrospective close-out — the other app's behaviors rewritten in THIS project's own files (user mandate 2026-11-02)

**END OF EVERY CONVERSATION — MANDATORY CLOSE-OUT:** at the end of every conversation, run the one-command close-out (§25.4) with the user's real usage block — the token counts: steps, input, cache-read, cache-write, output, reasoning, hit rate, and dollars. Write the ledger entry, the dated lessons entry, the index line and the TOP TRAPS lines, append any new rule, and run the retrospective analysis (§25.5) ending with the MEASURE line. NEVER invent, estimate or round a number; if the user has not pasted a usage block, ASK for the tokens and the price before writing anything. This close-out is mandatory even when the task looks trivial.

The user copied the Medical School Tutor BEHAVIORS over in spirit, not in wording. They must happen here, in Kilo's own tools and in this app's own files. Nothing in this section points at an MST file.

### 25.1 CHEAPEST-MODEL TRIGGER — runs ONLY when the user asks (exact)

Trigger phrases: "cheapest model", "find the cheapest model", "what's the cheapest endpoint", or a clear variant. When the user does NOT say one of those, skip this whole block: no price check, no config write, no model name, no stop-and-wait. Do the requested work and give the confirmation sentence in §25.2.

When the user DOES ask, do exactly this and nothing else until step 5:

1. Run `bash` → `powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1` from the project root. It prices every listed model against the REAL per-conversation averages in `scripts/token-usage.jsonl`.
2. Run `bash` → `node scripts/model-probe.js` for the live endpoint prices and capability flags.
3. Report the winner under BOTH bases — the RATE basis (price per 1M tokens) and the MEASURED basis (real dollars per conversation from the ledger). Recommend the model that wins both; when they split, say which wins which and why. For the full routing procedure, `read` `reference/rules/01-model-routing.md` §3 at that point — it is NOT injected, so open it on demand.
4. If the winner changed, write the winning model + provider into BOTH `.kilo/kilo.jsonc` and `kilo.json` at the project root. Keep those two files byte-identical — the VS Code extension reads `kilo.json`.
5. In the first visible response state the model, the endpoint slug, the $/1M input and output prices, and this sentence exactly: "pick it in the model picker (Ctrl+P → Models, or /models) to use it now."

**THE MODEL PICKER IS USER-INTERACTIVE.** You wrote the config; the user picks the model in the interface. Never claim you switched the model.

### 25.2 COST & QUALITY CONFIRMATION — one sentence, every conversation

Every conversation opens with one short plain-English sentence confirming: batched reads, one planned pass, batched verification, one rebuild/commit, correctness always ahead of token savings, and that you will read and NAME the read-before-touching material (§6a) for every feature you touch. Cost is always second to quality. This sentence is required whether or not the cheapest-model check ran.

### 25.3 END-OF-TASK LEDGER ENTRY — where the numbers come from

The AI cannot see the real token meter. The ONLY valid source is the usage block the user pastes, which looks like:
`128 steps · $0.44617 · In 4,328,286 · Out 39,528 · Reason 169,866 · Cache R 44,329,994 · W 0 · Hit Rate 91.1%`
Read it as: steps = 128, dollars = 0.44617, input = 4328286, output = 39528, reasoning = 169866, cache-read = 44329994, cache-write = 0. NEVER invent, estimate or round these numbers — a guessed number poisons every later "cheapest model" answer. If the user has not pasted a block, ASK for the tokens and the price before writing anything. A task with no usage block gets NO ledger entry and the close-out says so.

**TWO SEPARATE SETS OF RECORDS — NEVER MIX THE PROJECTS.** This project's cost ledger is [`scripts/token-usage.jsonl`](../scripts/token-usage.jsonl) with backups in `scripts/ledger-backups/`; both are gitignored and machine-local. This project's dated lessons and TOP TRAPS live in `LESSONS.md`; known project facts stay in §18 of this file. NEVER read from or write to the MST project's ledger or its `.roo/rules/01-mst-behavior-lessons.md` — those records describe a different app and would corrupt both sets of averages.

**WRITE THE LEDGER ENTRY WITH THE TRACKER** (one entry per task):

```
node scripts/token-tracker.js --add --in N --cache N --out N --reasoning N --cachewrite N --steps N --cost D --model "DeepSeek V4.1 Flash" --modelid deepseek/deepseek-v4.1-flash --provider <endpoint slug> --task "<short task label>" --outcome <success|pending-verification|verified> --note "<one line: what shipped>"
```

The tracker reads the model from `.kilo/kilo.jsonc` when `--model` is omitted and backs the ledger up before every write. Reasoning is billed at the completion rate — always pass it. Get the endpoint slug from the provider column of the price check or the `--report` output; combine provider + quantization (`streamlake/fp8`, not `streamlake`).

- **NEVER CLEAR THE LEDGER** unless the user explicitly says so ("clear the token tracking", "start the ledger fresh"). `--clear` refuses without `--confirm` for this reason. Size is never a reason to wipe it.

- **READ IT BACK WHEN THE USER ASKS ABOUT COST.** `node scripts/token-tracker.js --report` prints the per-model averages (tokens, steps, dollars per conversation). Answer "what's cheapest" from those REAL numbers plus the live endpoint prices from `node scripts/model-probe.js` — never from a guess. Compare like-for-like with `--by-task`, because a model used for only one kind of work has an average that reflects the tasks, not the model.

### 25.4 THE ONE-COMMAND CLOSE-OUT — do not spread it across turns

Run the close-out ONCE at the END OF EVERY CONVERSATION, as ONE `bash` call, from the project root:

```
node scripts/finish-retrospective.js --in N --cache N --out N --reasoning N --cachewrite N --steps N --cost D --model "…" --modelid … --provider … --task "…" --outcome … --title "THE ROUND NAME" --summary "one or two lines" --traps "TRAP ONE|TRAP TWO" --rules "the new rule text" --files "path/one.js path/two.js" --commit "<imperative message>"
```

It writes the ledger entry, the dated lessons entry, the index line and the TOP TRAPS lines into `LESSONS.md`, appends any new rule to §12.1 of this file, then commits and pushes. Every flag is optional — run only the parts you need. `--dry` prints the plan and writes nothing; `--selftest` proves the anchors against temp copies without touching the ledger or git. WHY ONE CALL: cost is steps times context size — a close-out spread over ~8 turns costs about $0.05 in an 80-step conversation. Keep the chat receipt under about 150 words; the detail belongs in the lessons file.

### 25.5 RETROSPECTIVE AND LESSONS — §12 carries the MEASURE, LESSONS.md carries the history

- **THE RETROSPECTIVE IS §12 AND IT ENDS WITH THE MEASURE.** The §12 self-review must end with a MEASURE line carrying the same real numbers — steps, input, cache-read, cache-write, output, reasoning, hit rate, dollars — plus one sentence on what went well and one on what to change. It is the same usage block as the ledger entry; write it once and use it twice.
- **DATED LESSONS AND TOP TRAPS LIVE IN `LESSONS.md`** — read its TOP TRAPS section before touching a feature that has a recorded trap, and append through the close-out script. Known project facts stay in §18 of this file. LESSONS.md is NOT auto-injected (not every task needs it); open it on demand, exactly like `reference/rules/01-model-routing.md`.
- **IF SOMETHING WENT WRONG, ADJUST THIS FILE IN THE SAME TASK (§12 item 3):** add a rule under §12.1, tighten an existing rule, or record a known fact in §18.

- **RULES-ONLY CHANGES NEED NO REBUILD.** A change to this file, `AGENTS.md`, `kilo.json`, `.kilo/kilo.jsonc`, or `.gitignore` is not bundled into the exe. Only `frontend/`, `backend/assistant_knowledge.md`, `backend/assistant_guidelines.md`, `backend/open_questions.json`, `backend/custom_node_registry.json`, and `backend/pod_status_helper.py` are bundled — those require the rebuild gate in §4.

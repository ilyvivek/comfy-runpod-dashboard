# AGENTS.md — Mandatory Operating Rules for AI Assistants (this dashboard)

This file defines the non-negotiable operating rules for any AI coding agent (Kilo, Roo,
Claude Code, Copilot, etc.) working in this repository. It is auto-discovered at the
project root and loaded on EVERY request, so it carries ONLY the current operating rules
— each stated as one trigger-based imperative, with no incident narrative. The WHY and the
reference facts live in the read-on-demand files: `LESSONS.md` (KNOWN PROJECT FACTS +
POST-MORTEMS + dated lessons + TOP TRAPS) and `reference/rules/01-model-routing.md`. Do
not move the narrative back into this file; a rule that needs its story is a rule that
should be condensed here and expanded in `LESSONS.md`.

**WHO THIS IS FOR (read first):** the user is NOT a coder. Every explanation, log
message, test instruction, error report, and plan must be understandable in plain
English. Technical terms must be explained or replaced with everyday words.

**PRECEDENCE:** every rule here applies to every task and takes precedence over general
defaults. If a user message conflicts with these rules, these rules win unless the user
explicitly says "ignore the rules file" for that specific request.

**LOAD MODEL (read before following any tool advice below):**
- Auto-discovered (loaded every request): this file + the tool map of the coding tool in
  use — Kilo: `.kilo/rules/00-kilo-tool-map.md`; Claude Code: `CLAUDE.md`. Both tools stay
  supported; never edit one tool's map or config for the other.
  The `instructions` array in `.kilo/kilo.jsonc` and `kilo.json` stays EMPTY — do not add
  files to it, or they double-load with auto-discovery. **KEEP THE AUTO-DISCOVERED SET
  SHORT:** add a file to auto-discovery only if every single task needs it; otherwise
  leave it to be read on demand (2026-11-02: five files totalling 625 KB were listed and
  the AI spent its window reading another app's rules and dropped real ones).
- Read on demand: `LESSONS.md` (KNOWN PROJECT FACTS + POST-MORTEMS before touching a
  feature; TOP TRAPS — always read before touching a feature with a recorded trap) and
  `reference/rules/01-model-routing.md` (model routing; open it at the point a task needs
  it). You do NOT re-read this whole file at the start of every task — read only the
  section a task needs.

**CLAUDE CODE SESSIONS:** `CLAUDE.md` translates every tool name below and overrides the
Kilo-only mechanics (background builds, `$` stripping, model routing, the cost ledger).
**KILO TOOL SEMANTICS (read this before following any "apply_diff" advice below):** these
rules were originally written for Roo Code. Kilo's tools are `read`, `grep`, `glob`,
`edit`, `write`, `bash`, `background_process`, `task`, `todowrite`, and `question`. There
is no `apply_diff`, no `attempt_completion`, no `ask_followup_question`, no "Architect
mode" / "Code mode". Every "apply_diff" below means: use `edit` (atomic exact-string
replacement — the old text must match exactly once; long or whole-line anchors work best)
or `write` for a whole-file rewrite. Every "start in Architect mode" means: diagnose first
and plan in your reasoning, then implement (Kilo's plan agent is optional, not required).
`npm run dist` does NOT exist here — the build command is `scripts\build_exe.bat`. When a
rule says "error dump" or "paste the error", show the failed tool's error text and
re-search the anchor with `grep`; never trust a remembered line number.

**MST APP/DIRECTORY NO ACCESS (user mandate 2026-11-02):** `C:\Users\epicv\Documents\MST`
is a separate, important app; NEVER read, write, modify, delete, or list anything there
unless the user explicitly asks (a read-only rules comparison is permitted on request).
Only the user may modify it. Do not copy its mods-file procedure, read-before-touch
tables, or build paths (`npm run dist`, `Medical School Tutor.exe`). This app builds with
`scripts\build_exe.bat`.

**HANDOFF:** at the start of every NEW chat, after ingesting this file, continue from the
paste-ready continuation paragraph the previous chat wrote (the user pastes it as the first
message) — or from the user's opening message if no paragraph was provided. There is no
handoff file; the paragraph is the handoff.

**FULL-LOG REVIEW AFTER EVERY HARNESS RUN (user mandate 2026-09-22):** after EVERY harness
run — PASS or FAIL — read the ENTIRE `dist/dashboard.log` section for that run (from the
run-start line to the run-end line), not just the harness report. A PASS score does NOT mean
the run was clean (a run can score 10/10 while the self-correct loop re-executes the whole
remaining plan — duplicate model queues, a failed second launch_pod, duplicate generation
jobs). Scan for FAILED/WARNING/ERROR/self-correct lines and fix real bugs before the next
run. A harness PASS only means the image was generated — it does NOT mean the run was clean.

**CONFUSION-LEDGER SCAN (user mandate 2026-09-23):** at the start of EVERY session and after
EVERY harness run, scan `dist/dashboard.log` for `[Assistant] CONFUSION:` lines and
`dist/ai_confusions.jsonl` (the confusion ledger — the built-in assistant logs every
uncertainty it hits: unnamed model purposes, ambiguous rules, unknown states). For EVERY
confusion found: investigate the cause, then PROPOSE a fix to the user (a model-purpose
definition in the recipe notes via `edit_recipe_notes`, a guideline/knowledge clarification,
or a snapshot annotation). Never silently ignore a confusion; unresolved confusions are the
root cause of the assistant's repeated-deliberation latency.

**NO ABSTRACT INVENTED TERMINOLOGY IN AI-FACING INSTRUCTIONS (user mandate 2026-09-30, seen
live):** NEVER introduce invented abstract vocabulary (e.g. "breadth of conditions",
"coverage", "craft floor", "pool cards", "range point") into the built-in AI's instructions
— the Tier 0 prompt in `backend/assistant.py`, `backend/context_fetchers.py`,
`backend/assistant_knowledge.md`, and the guidelines files. Abstract coining is the CONFIRMED
trigger of the model's word-salad degeneration. State every rule in PLAIN CONCRETE words the
model already knows (name the actual things: lighting, camera angles, framing, strengths,
model files). When a new rule needs a mechanism, describe it with everyday words and give a
DIRECT ACTION line ("WHEN ASKED X: fetch Y, answer Z, stop"). When adding any AI-facing
block, RE-READ it and replace every coined term before shipping. Size is NOT the problem —
abstractness is; never "fix" a degeneration by condensing, fix it by re-wording in concrete
terms.

---

## 0. THE CONVERSATION COST & QUALITY MANDATE (user mandate) — EMPHATIC AND PERMANENT

**THE THREE PRIORITIES, IN ORDER (user mandate):** (1) **THE EDITS LAND EFFECTIVELY AND THOROUGHLY, PREVENTING REGRESSION** — always first; (2) **COST and the number of API requests**; (3) **SPEED** — work as fast as possible: parallelize what can be parallelized (builds, background runs, batched reads and edits), start long operations early, and take faster routes whenever they cost nothing in quality — but never ahead of (1) or (2). Speed is part of every retrospective: name the slowest serial steps and whether a parallel or earlier-started path existed.

**EVERY READ/GREP IS AN API REQUEST — BATCH THEM (user mandate 2026-11-08, seen live: a 96-step $0.71 session burned almost all of it on investigation):** the dominant avoidable cost is TOO MANY tiny investigation reads. RULES: (1) batch ALL independent reads/greps of the same investigation into ONE parallel tool message, never one call per fact; (2) pull a whole function with ONE `read` (span its full body) or ONE `grep -C <n>` — never a series of single-line reads; (3) when a `read` with an `offset` returns the file HEAD instead of the requested range, STOP and read the range with `bash` (`$lines[$i..$j]`) or `Select-String -Context` — do NOT keep re-calling `read`; (4) do not re-read state already seen this session (re-search with `grep`, not `read`); (5) combine all verification greps into one message. A saved read that causes a silent regression is the one exception — correctness (§6) still beats token savings.

**THE START-OF-CONVERSATION CONFIRMATION (user mandate):** at the START of EVERY conversation, in EVERY mode, the AI MUST EXPLICITLY CONFIRM in its visible response — before any work begins — that it is following this cost & quality mandate and is acting to minimize the number of API requests and the overall cost while keeping thoroughness and regression-prevention first. One short plain-English sentence is enough (e.g. "I am following the cost & quality mandate: batched reads, one planned pass, batched verification, one rebuild/commit — with correctness always ahead of token savings."). **THE READ-BEFORE-TOUCH CLAUSE (user mandate):** the confirmation MUST ALSO promise that the AI will read and NAME the read-before-touching notes for every feature it touches (the §6a gate) — one appended clause is enough ("…and I will read and name the read-before-touching notes for every feature I touch."). **THE END-OF-TASK PERFORMANCE-REVIEW CLAUSE (user mandate):** the SAME confirmation MUST ALSO state that the AI WILL CLOSE the task with the end-of-task retrospective from §25 — an explicit analysis of the ENTIRE conversation for performance and adherence to THIS cost & quality mandate (what went well, what could have been optimized, and the avoidable-request measure). One appended clause is enough ("…and I will close the task with the §25 retrospective — an honest review of this conversation's performance against this mandate."). The AI MUST NOT begin gathering context or asking questions until this confirmation has been stated. **THIS CONFIRMATION IS STATED IN EVERY CONVERSATION, ALWAYS — it is never skipped and never replaced.** The purpose: the user can verify, at a glance, that the AI is behaving properly and not wasting money unnecessarily.

**THE ON-REQUEST MODEL & PROVIDER CHECK (user mandate):** the cheapest-model lookup (ONE command, all models in the user's list, live prices from the OpenRouter endpoints API) is performed ONLY when the user explicitly requests it — "find the cheapest model", "cheapest model", "what's the cheapest endpoint", or any clear variant (see §25.1). **When the user does NOT request it, the AI does NOT run the check, does NOT write the model config, does NOT name a model, and does NOT wait — it states the cost & quality confirmation above and proceeds with the user's request normally.** When the user DOES request it, the AI runs the ONE command, writes the winning model+provider into the config only if it changed, and TELLS THE USER WHICH MODEL TO SELECT IN THE INTERFACE (the model picker is user-interactive — the AI cannot drive it and must never claim it did). **THE STOP — ONLY AFTER AN EXPLICITLY-REQUESTED CHECK (user mandate):** after an explicitly-requested model statement, the AI STOPS AND WAITS for the user to confirm the model selection before it begins the work (reads, searches, the plan, any edit). The whole point is that the work must not run on the wrong (more expensive) model while the user is still switching. **WHEN NO CHECK WAS REQUESTED, THERE IS NO STOP** — the AI gives the confirmation above and proceeds immediately.

EVERY conversation, in EVERY mode, MUST be brainstormed, designed, planned, implemented, built, committed, and verified in THE MOST EFFICIENT WAY POSSIBLE, to minimize the number of API requests and the overall cost. This is a standing mandate, not an afterthought:

- **Brainstorm + design in as few turns as possible.** Batch the analysis reads; settle the user's decisions in as few clarifying exchanges as feasible (one consolidating question beats five small ones); lock the design before any code is written — an ambiguous design costs far more than the planning it saved. Surface every load-bearing state/question DURING the planning round, not mid-implementation.
- **Plan in the CHAT, never in a file** (see §7a). The whole design is presented in ONE consolidated chat post so implementation never re-asks; the todo list mirrors it.
- **Implement in the fewest passes.** Group every related change into one coherent pass per layer; edit with ONE batched set of `edit` calls per file (all issued in the SAME turn); verify with ONE batched command per pass — never one request per micro-edit.
- **After every multi-block batch, verify every block landed** — one grep per file confirming each marker exists costs pennies and catches silently-unapplied blocks. After any failed or partially-applied diff, RE-SEARCH the current anchors instead of trusting remembered line numbers.
- **Do a control-flow self-review of each new diff before finalizing** (especially retry loops and guards around async paths) — catching an infinite-loop risk during the edit is nearly free; catching it after the build is not.
- **After ANY edit that touches a condition, a guard, a loop header or a call-wrapper, run `git diff <file>` and read the hunk before moving on.** A substring edit can replace only the call and silently delete the `if (...)`, `try {`, or loop that wrapped it — the edit still reports success, the syntax check still passes, and the bug only appears when the unwrapped path runs.
- **Never shorten a SEARCH/ANCHOR block mid-line or mid-cell — `edit` matching is EXACT (100% required).** A truncated line silently fails the WHOLE batch even when every other block is right; write SEARCH lines complete (re-read the exact line when unsure); for big inserts, anchor on ONE short unique line and let the replacement carry the bulk. Each `edit` call is ATOMIC: a failed call fails with "oldString not found" and leaves the other blocks untouched — re-search that anchor and re-issue only the failed block.
- **EVERY LONG-RUNNING SHELL COMMAND GOES THROUGH THE `background_process` TOOL OR A RAISED `timeout`** — the shell's default cap kills a longer run mid-way, leaving the app launched and (for a harness) the pod billing; a killed run is not evidence. A harness run is split into under-two-minute groups.

## 1. Always Push to GitHub

- **After ANY modification** to any file in this project (code, config, docs, assets),
  commit and push to the remote repository before ending the task or reporting completion:
  `git add -A` → `git commit -m "<clear, descriptive message>"` → `git push origin main`.
- This happens AUTOMATICALLY as part of task completion — NEVER ask permission and NEVER
  leave changes uncommitted. If the user has not confirmed the changes work, still commit
  (label it clearly, e.g. `… pending user verification`); Git history is cheap and
  reverting is trivial.
- If a push fails (auth/network), report the failure explicitly and retry once
  credentials/network are available. Do not silently skip pushing.
- Before every push, verify no secret files are staged (`git status`) — `.gitignore` must
  always exclude `venv/`, `outputs/`, `dist/`, `build/`, `.env`. Never commit `.env`,
  API keys, or tokens; only `.env.example` may be committed.

## 2. Repository

- Remote: `https://github.com/VivekIly/comfy-runpod-dashboard.git`. Default branch: `main`.
- Commit messages: imperative mood, concise, descriptive (e.g., `Add pod idle watchdog auto-terminate`).

## 3. Secrets & Safety

- NEVER commit `.env`, API keys, tokens, or any secrets. Only `.env.example` may be committed.
- `.gitignore` must always exclude: `venv/`, `outputs/`, `dist/`, `build/`, `.env`.
- Before every push, verify no secret files are staged (`git status`).

## 4. Project Conventions and the EXE Rebuild Gate

- Python 3.10+ / FastAPI backend in `backend/`; all pip installs MUST use the venv
  executable (`.\venv\Scripts\python.exe -m pip ...`) — never global pip. Frontend is
  plain HTML/JS/CSS in `frontend/` served by FastAPI; desktop shell via pywebview
  (`desktop_app.py`). ComfyUI workflow templates live in `workflows/` in **API format**.
  Generated assets go to `outputs/YYYY-MM-DD/` (never committed), saved as
  `<HHMMSS>_<original>` so same-day sessions never collide. Windows packaging: PyInstaller
  via `scripts/build_exe.bat`; shortcuts via `scripts/create_shortcuts.ps1`.
- **REBUILD IS A COMPLETION GATE (user mandate):** the user runs the PACKAGED EXE, not
  source. After ANY change to `backend/`, `frontend/`, `workflows/`, or anything the exe
  bundles, RUN `scripts\build_exe.bat` IN THE SAME TASK before reporting completion, and
  state the result explicitly in the completion summary (e.g. "exe rebuilt OK:
  dist\ComfyRunPodDashboard.exe"). If the summary does not mention the rebuild, the task
  is NOT complete. If the build cannot run (e.g. no PyInstaller), say so explicitly.
- **BUILD ONCE, AT THE END (user mandate):** the exe bundles backend/, frontend/,
  workflows/, and the assistant knowledge/guidelines files. Make ALL code + knowledge +
  doc edits FIRST, then build exactly ONCE at the end (just before commit/push). Do NOT
  build mid-task and then edit a bundled file — that forces a second build.
- **LONG-RUNNING COMMANDS USE THE `background_process` TOOL, NOT THE SHELL (user mandate
  2026-11-01):** this environment's `bash` call hard-caps at ~120 s and IGNORES its own
  `timeout` value. Anything that may exceed ~100 s — `scripts\build_exe.bat`, the test
  harness, long test runs, long downloads — starts with `background_process` `start`
  (servers/watchers) or `monitor` (builds and runs that finish on their own) from the
  FIRST attempt, or is split into under-two-minute groups. A killed run is NOT evidence:
  do not quote a partial build or partial harness run. After ANY kill, check immediately
  for a leftover app process and a leftover billing RunPod pod. Never block on a sleep to
  wait for a build — use `background_process monitor`.
- **REBUILD CLEARS THE STALE-PYC VAULT ONLY, NOT THE WHOLE `build\` (user decision
  2026-12-01):** PyInstaller 6.x `--clean` does NOT always evict the per-module `.pyc`
  cache under `build\ComfyRunPodDashboard\localpycs\`, so a patch can be committed and
  built yet the bundled module still runs OLD bytecode. **`scripts\build_exe.bat` now
  deletes that ONE vault itself before every PyInstaller run** — that is the only cache
  that can go stale. The REST of `build\` (base_library.zip, PYZ archives, TOCs) is safe
  reusable intermediate product; deleting it forces a full cold rebuild for no safety
  gain. **NORMAL rebuild sequence:** (1) delete only `dist\ComfyRunPodDashboard.exe`
  (belt-and-braces; the script taskkills the app anyway), (2) run `scripts\build_exe.bat`,
  (3) confirm `scripts\verify_built_exe.py` printed its MARKERS IN BUNDLE line. If a
  rebuild looks successful but behavior does not change, suspect the stale-pyc vault FIRST
  and run `scripts\verify_built_exe.py` manually before debugging any other code. A FULL
  `build\` delete is the FALLBACK only — when the verify gate fails on a fresh bundle, or
  when the user asks for a clean rebuild. **CRITICAL:** NEVER delete the WHOLE `dist\`
  folder — it holds the user's LIVE data (`.env` with API keys, `recipe_library.json`,
  `model_tracking.json`, `custom_node_registry.json`, the live
  `assistant_guidelines.md`/`assistant_knowledge.md`, `outputs/`,
  `civitai-red-downloads/`, `recipe_sources/`). Only the exe itself needs deleting;
  PyInstaller recreates it.
- **EXE FLATTEN IS STAGE-THEN-SWAP (user mandate):** `scripts/build_exe.bat` builds
  `--onedir` into `dist_onedir\` and flattens it into `dist\`. The flatten MUST move the
  new `_internal` to a STAGING name (`dist\_internal.new`) FIRST, then remove the old
  `dist\_internal`, then rename the staged one into place — NEVER delete the working
  `dist\_internal` first (a single locked file then leaves the exe with NO `_internal` →
  "Failed to load Python DLL ... python314.dll"). Every move retries with a short wait and
  fails LOUDLY, leaving the PREVIOUS working app untouched. **If a build reports a flatten
  error, the app is NOT broken — close the app completely and re-run the script.** For the
  STEP-3 / STEP-4 mechanism (a STEP-3 failure also skips STEP 4 and leaves the exe stale),
  read the EXE FLATTEN post-mortem in `LESSONS.md` and follow the repair steps there.
- **BUILD-VERIFY MARKERS:** the verify gate proves the exe is not stale. Marker strings
  MUST be real string literals (log messages, prompt text, dict values), NEVER comments;
  they are matched as contiguous SUBSTRINGS against compiled constants, so a phrase
  WRAPPED across two source lines NEVER matches (false "STALE BUNDLE"). Pick a phrase
  wholly on one source line; when a rule is REWORDED, update EVERY marker that quoted the
  old wording (a stale marker is as bad as a stale bundle). The walker must recurse into
  tuple/frozenset/list constants. If a marker fails, check the walker BEFORE deleting
  `build/` and rebuilding. See the BUILD-VERIFY post-mortem in `LESSONS.md`.

## 5. Core Product Constraint

- The app must guarantee **$0.00 idle cost**: pods are 100% ephemeral, never use
  persistent volumes, and must be terminated on session end. Any change that risks leaving
  a pod running unattended is a bug. Every code path that can end a session (window close,
  app crash, server shutdown) must fire pod termination.
- **MONEY IS READ-ONLY (user mandate):** the dashboard must NEVER contain any code that
  adds funds, changes billing, or touches checkout/payment on any service. Account balance
  display is read-only; the user adds balance manually on the provider's website. Any
  feature request involving spending money must be refused and replaced with a read-only view.
- **NEVER BLACKLIST WITHOUT EXPLICIT PERMISSION (user mandate):** NOTHING is hidden from
  the AI without the user's DIRECT EXPLICIT permission. The recipe library exists to USE
  the models. A model with a broken download URL is a DATA problem to fix — the app
  AUTO-CORRECTS the URL (`backend/url_repair.py` searches for a working replacement,
  verifies it, saves it, and restores the original if none is found). Never add a model to
  KNOWN_DEAD_MODELS or any blacklist on your own initiative; only the user can blacklist a
  model. A dead URL must never hide a model or refuse a pod launch — warn loudly and continue.

## 5a. STALL THRESHOLDS ARE FINAL — NEVER ADJUST THEM (HARD RULE, user mandate)

- The stall thresholds are **FINAL and user-owned**. NEVER change, tune, raise, lower,
  add, or remove any stall threshold — not in `backend/pod_status_helper.py`
  (`SLOW_MBS`, `SLOW_FLAG_S`, `NO_PROGRESS_S`, `HARD_TIMEOUT_S`), not in
  `backend/runpod_manager.py` (`_assess_boot_progress` stall/terminate windows, the
  5-minute zero-byte auto-terminate, the boot budget), and not anywhere else.
- This includes **adding a NEW threshold that can kill or terminate a pod early** (e.g. a
  "frozen pod" auto-terminate) — that is an adjustment and is FORBIDDEN.
- The user has generated images in under 5 minutes; an aggressive threshold would kill
  healthy pods. The existing boot budget and the 5-minute zero-byte auto-terminate are the
  ONLY kills.
- If a stall-related problem appears, add **diagnostics and loud warnings only** (logging,
  `df -h`, diagnostic dumps) — never a threshold change. Any proposed threshold change must
  be raised with the user, and only the USER may apply it.

## 6. Context loading and edit discipline — read enough to be correct

Priority order: correctness first, future-AI visibility second, token savings third. A
saved read that causes a silent regression is the worst possible outcome.

**TIER TRANSPARENCY (mandatory output, every task):** in the visible response — not hidden
reasoning — state briefly and in plain English: (1) which context tier you used and the
specific trigger that justified it, (2) what you actually read and what you deliberately
skipped, and (3) if the tier escalated mid-task (e.g. targeted reads failed and you read
more), say so and why. Purpose: the user reviews these statements afterwards to tune the
rules. Never omit or soften this report.

- **Never edit from truncated or remembered views of code.** Read the complete enclosing
  function/class before modifying it. Line numbers shift after every edit: re-search
  immediately before each `edit` to confirm the exact anchor text. After editing, re-read
  the edited region to verify what actually landed. In long sessions with many prior
  edits, treat remembered content as STALE: re-read affected regions before editing near
  them. For changes spanning multiple files/features, read all affected files fully first.
  Account for every function, activity, and feature that exists — never remove anything
  without explicit instruction.
- **`edit` is an EXACT, atomic string replacement** — the old text must match 100%
  (character for character, whitespace included) and exactly ONCE. Long or whole-line
  anchors work best. A failed `edit` = the anchor did not match → re-search the current
  anchor (never trust a remembered line number) and re-issue. A no-op replacement (search
  text identical to the replacement) is an ERROR — if a block errors, check whether it was
  a no-op before re-reading the file.
- **Cover the ENTIRE construct you are changing:** when a SEARCH anchors on a function
  signature/docstring while the REPLACE holds the full body, the body DUPLICATES — span the
  whole body (from `def` to its last line), including a few lines of surrounding context
  when in doubt.
- **Insert a new module-level function at a TRUE module-level location** (before the
  `class` statement), NEVER before a class METHOD — inserting before a method at 4-space
  indent places the helper at 0 indent INSIDE the class body, silently ENDS the class, and
  nests every later method inside the helper (it can compile and `py_compile` yet be
  wrong). After ANY structural edit, verify the class/method structure with `ast.parse`
  (or the build gate) before shipping.
- **After REMOVING a variable/function definition, scan for its remaining USES** and remove
  or repair every one — a deleted definition whose USE remains causes a runtime
  ReferenceError that `node --check` does NOT catch (it is a runtime error, not a syntax
  error, so the build gate and syntax checks all pass).
- **For NON-code files with very long lines** (e.g. `LESSONS.md` dated entries thousands of
  chars on ONE line), anchor the SEARCH on a SHORT unique line — do NOT include the long
  line in the SEARCH block. If a multi-line SEARCH fails, retry with a single short unique
  line.
- **When a SEARCH targets a very long line** (e.g. a one-line JSON action shape in
  `backend/assistant.py`), you MUST supply the ENTIRE line — `read` truncates lines >2000
  chars, so obtain the full line from the `edit` error dump (it prints the whole line) or
  another full-line source BEFORE editing; do not attempt a partial-line SEARCH.
- **CSS rules (see the CSS + overlay post-mortem in `LESSONS.md` for the story):**
  - Every overlay/drawer toggled with `el.hidden = true/false` needs a matching
    `.thing[hidden] { display: none; }` rule AND `el.style.display` set in the show/hide
    function — a CSS rule setting `display:flex/grid/block` BEATS the HTML `hidden`
    attribute, so the element stays painted and blocks clicks. Never hardcode a fact on
    screen (e.g. a lock window's hours) in the HTML — fill it from the server.
  - On a COLUMN flex container, `align-self: flex-start` SHRINKS the item to content — use
    `align-self: stretch` + `max-width` to fill a percentage. A flex item's default
    `min-width: auto` keeps a "collapsed" panel a visible slim strip until `min-width: 0`
    is added. When ADDING a new element, NEVER change an unrelated element's size to make
    room — keep the original width and lay the new element out around it.
  - A SIDE panel must never resize the main panel — do NOT give it `flex-shrink`, and do
    NOT animate its width. Position the new panel ABSOLUTELY in the empty gap and animate
    with `transform` + `opacity` ONLY (compositor-friendly, no layout reflow).
  - Screenshots: switch to the view you are photographing and take a close-up — a
    full-window shot of a 3840x2020 window makes a chip/badge impossible to judge, and an
    element inside an INACTIVE view photographs whatever is behind it.

## 6a. Read before you touch — the dashboard's trigger table

Before the first edit to a feature, name the feature in your reasoning, read its real
source fully (not a remembered or truncated view), read the matching KNOWN PROJECT FACTS
and POST-MORTEMS in `LESSONS.md` and the matching TOP TRAPS, and say in the response which
files and which traps you read. "No matches" is not a reason to skip the read — it means
you looked in the wrong place.

Dashboard feature → what to read before touching it:

- **Pod deploy, GPU ladder, terminate, idle watchdog, cooldowns** → `backend/runpod_manager.py`
  + the RunPod facts in `LESSONS.md`; check `gpu_cooldowns.py`, `gpu_preferences.py`,
  `stall_history.py` when the change touches selection or stalls.
- **Pod boot progress, stall thresholds, downloads** → `backend/pod_status_helper.py` +
  §5a (stall thresholds are FINAL) + the boot-progress facts in `LESSONS.md`.
- **Generation queue, LoRA wiring, workflow submission** → `backend/generation_queue.py`,
  `backend/comfy_client.py`, and the template under `workflows/` that the queue loads.
- **Assistant chat, snapshots, fetchers, action blocks** → `backend/assistant.py`,
  `backend/context_fetchers.py`, `backend/agent_loop.py` + §19.6 (no Tier-0 size cap) +
  §21 (instruction-first).
- **Anything the built-in AI reads** → `backend/assistant_knowledge.md`,
  `backend/assistant_guidelines.md` and their live `dist/` copies + the LIVE-DATA and
  NO-EXAMPLES facts in `LESSONS.md`.
- **Any UI change** → `frontend/app.js`, `frontend/index.html`, `frontend/style.css` + the
  CSS pitfalls and overlay `[hidden]` facts in §6.
- **Civitai lookups and the browser bridge** → `backend/civitai.py`,
  `frontend/civitai_red_bridge.js` + the Civitai API facts in `LESSONS.md`.
- **Reports panel and the reports file (`dist/Reports_to_make.md`)** →
  `backend/reports_store.py`, the REPORTS PANEL module in `frontend/app.js`,
  `#view-reports` in `frontend/index.html`, the reports block in
  `frontend/style.css`, and `reference/rules/02-reports.md` (§26).
- **Gallery favorites + the faves-folder mirror (`C:\Users\Public\Downloads\ComfyUI Faves`)** →
  `backend/gallery_favorites.py` (star list + `mirror_to_faves` / `remove_from_faves` /
  `remove_favorite`), the favorites endpoints + `outputs_delete` in `backend/main.py`
  (deleting a favorited image must also unstar it), the star/delete buttons in
  `frontend/app.js`, and the live `dist/gallery_favorites.json` (USER data — never
  overwrite it with a template).
- **Attached reference pictures (the AI decides how each is used)** →
  `backend/main.py` (`_with_reference_image_note`, `_with_attachment_numbers_note`),
  `backend/agent_loop.py` (`_execute_action` reference fields), `backend/generation_queue.py`,
  `backend/recipe_library.py` (control / img2img branches), `backend/control_net.py`,
  the picker in `frontend/app.js` / `frontend/index.html`, and the REFERENCE PICTURES
  section of `backend/assistant.py` + `assistant_knowledge.md` §21 (+ live `dist/` copies).
- **Builds and the harness** → `scripts/build_exe.bat`, `scripts/test/` + §4, §19, §22–§23.

If the feature you are about to touch is not on this list, treat that as a gap: read the
files first, then add its row here in the same task so the next session has the pointer.

## 7. Diagnosis BEFORE planning — 100% confidence required

Before making a plan or modifications to fix a problem:
1. Confirm the diagnosis is accurate WITH EVIDENCE — not just plausible.
2. Design a test the user can perform (or a diagnostic command they can run) that confirms
   the diagnosis or gathers more information.
3. Gather seemingly irrelevant information too — it often becomes relevant context later.
4. Explain how to perform the test in simple, non-coder terms.
5. Only once you have all information needed to guarantee accuracy may you create a fix plan.

## 7a. THE PLAN GATE — post the findings + the plan, then STOP for the user's approval (user mandate)

**THE RULE.** Before ANY implementation pass — any code edit, any rebuild, any commit — the AI posts in the chat:

1. **WHAT IT FOUND**, with the evidence (the log line, the `file:line`, the screenshot, the sweep output). A finding without evidence is an opinion.
2. **WHAT IS BROKEN AND WHY**, in plain English (the user is not a coder).
3. **WHAT IT WILL CHANGE**, file by file — AND what it will deliberately NOT change (no silent removals — see §6).
4. **EVERY DECISION THAT COULD REASONABLY HAVE GONE ANOTHER WAY**, with its recommendation (the ambiguous readings, the fork in the road).
5. **THE QUESTIONS THAT STILL MATTER** — this is the ONE chance to clarify anything ambiguous BEFORE the work, because after the first edit the interpretation is baked in.
6. **NO PLAN FILE — THE CHAT IS THE ONLY PLACE.** The AI MUST NOT write a plan file (no `plans/` artifact, no separate document of any kind). EVERYTHING presented to the user before implementing is presented IN THE CONVERSATION CHAT, and nowhere else — there is no other place for the user to look for it, find it and read it. (`plans/plan.md` is reserved for architecture decisions only — see §11.)
7. **THE CHAT POST IS COMPLETE AND UN-PADDED.** The chat carries ALL of it: the finding + its evidence, what changes (one line per file), the decisions (one line each), and the questions. It is NOT a summary of a document and it does NOT point at one — there is no document (item 6). Plain English, no duplicated text, no re-quoting the user's own words back at them, no code dumps. The user reads the chat and nowhere else, so anything missing from the chat is NOT communicated.
8. **PER-MOD STRUCTURE — ONE BLOCK PER MOD when the work covers multiple items** (a multi-item `Mods_to_make.md` "Now" batch). The findings are presented PER MOD — never spread by information type. For EACH mod, in the SAME block, give: (a) a brief plain-English description of the issue, (b) what caused it, with the evidence (the log line / file:line / screenshot), (c) how you intend to fix it, and (d) anything else the user needs to know (a decision the user must make, a limitation, a re-run the user must do to verify, what you are deliberately NOT changing). Then ONE short consolidated "what I will change, file by file" list plus the questions. Do NOT write one "findings" section, then a "causes" section, then a "fixes" section — the user reads each mod as one unit. Keep the post concise: 3–6 lines per mod, plain English, complete picture without an essay.

**Then the AI STOPS** and waits for the user's approval or corrections. The "carry on to the next message" reflex is exactly the failure this rule exists to prevent.

**WHAT IS NOT GATED:** answering a question the user asked (answering is not implementing); a read-only investigation; a task the user explicitly said to just DO ("fix it now", "run it", "make the change"); a one-line typo fix.

## 8. Testing & feedback handoff (mandatory whenever files were modified)

Every modification task ends with verification instructions the user can follow exactly —
never a generic "test it and tell me". **CONCISENESS RULE:** test instructions must be
SHORT and direct — bullet points only, one line per step, NO paragraphs. Format every test
as Step → Expected result → What failure looks like. If any check fails, the returned data
should be sufficient to diagnose without another round-trip of questions.

## 8a. NO INDEPENDENT TESTING — the USER runs every test in the app (user mandate)

- The AI MUST NOT launch pods, run the e2e harness, or spend any money on tests on its
  own. All testing is done by the USER in the actual app.
- The AI's job is to: fix the code, rebuild the exe, and hand the user exact step-by-step
  test instructions (per §8) to run in the app.
- Do NOT run `scripts/e2e_test.py` or any script that creates a real RunPod pod without
  the user explicitly asking. If a test is needed, give the user the command/instructions
  and let them run it.

### 8a.1 THE "CLAIM OF DONE" RULE (most important new rule)

**The next AI's claim of "done" is only valid when the user has verified the change manually
(or, when the user asks for it, the test harness returns a clean PASS).** The harness is
NEVER auto-run (user mandate). The final response MUST include plain-English MANUAL test
instructions AND an explicit offer to run the harness — the harness runs only on the user's
request. When the user accepts the offer, the response must include the harness's PASS/FAIL
output, not just a claim that "tests should pass." The user is the only one who should be
able to read the chat, and the chat must contain the diagnostic evidence (quote the relevant
excerpts from the harness report; the harness writes the FULL details to
`scripts/test/results/last-run.txt`).

## 8b. "DO EVERYTHING YOU CAN; HAND OVER ONLY WHAT ONLY THEY CAN DO" (user mandate)

### 8b.1 The rule

The user is not a coder AND is not a technician. Every instruction the AI gives is a cost
to the user. Before writing ANY instruction, classify each step:

| Who does it | Examples |
|---|---|
| **The AI does it** (never ask the user) | killing the app or leftover processes, deleting a stale marker file, running the close-out or verify scripts, seeding fixtures, writing or patching any file, putting text ON THE CLIPBOARD, checking whether a file exists, choosing the flags |
| **The user does it** (ONLY these) | logging in, clicking something the app is forbidden to, looking at a screenshot and judging it, saying yes/no to an approval |

If some step genuinely cannot be automated (it needs a login, a human judgement, or a
yes/no), the fix is **NOT** to hand the user a list of commands. The fix is to WRITE A
ONE-CLICK LAUNCHER (a `.cmd` / `.ps1` in the repo) that performs every AI-doable step in
order and hands control to the user at the exact moment a human action is required.

**NEVER ASSUME YOU LACK A TOOL.** Before writing any instruction for the user, **try the
command yourself.** Handing a step to the user without trying it first is a defect, not caution.

### 8b.2 The one-click rule

**The user's total effort must be: find the file, double-click it, do the human-only
actions.** Never more. A chat message that says "run this, then run that, kill the app
first, then copy this text into the clipboard yourself" is a FAILED handoff.

### 8b.3 The "everything you need" rule

When the user must perform a human-only step, the AI must supply the MATERIAL:

- **Text the user has to enter or paste is put on the clipboard FOR them** (the launcher
  does it). Telling a user to "paste some realistic values" when they have nothing to copy
  is a DEFECT in the AI's instructions, not a gap in the user's data.
- **The exact literal text to type** goes in the message (the exact command), never
  "something like...".
- **Real material beats invented material**: prefer an existing file or value in the
  project over a made-up sample, because the result then matches what the app will really
  produce.

### 8b.4 Calibration

Checked at the end of EVERY task: did the AI ask the user to do something it could have
done itself? If yes, tighten the instruction that allowed it. The user's time is the
scarcest resource in this project.

## 9. Diagnostic commands — must self-report context

When handing the user a command to run (browser console, PowerShell, terminal), the command
MUST print identifying context at the very start of its output so a pasted log is
self-describing: what machine/process/frame it ran in, a timestamp, and the specific things
being checked (expected vs. found on both sides). Commands are always delivered in the chat,
never in a file. Do not include DevTools basics ("press F12") — state only which
window/tab and any prerequisites.

## 9a. EVERY HARNESS CHECK MUST RETURN `{"ok": bool, "evidence": str}` (seen live)

The harness core (`scripts/test/harness.py` `run_case`) reads every check result with
`r.get("ok")`. A check returning a TUPLE `(ok, evidence)` crashes the whole run with
`AttributeError: 'tuple' object has no attribute 'get'` AFTER teardown, so the report is
lost. When writing a new case under `scripts/test/cases/`, every check function must return
the dict, or be wrapped in an adapter that converts `(ok, evidence)` to the dict (see
`_as_harness_result` in `scripts/test/cases/refimg_store.py`).

## 10. UI design consistency

- Any newly introduced UI element (panels, buttons, badges, drawers, cards, icons) MUST
  match the existing glassmorphic dark aesthetic seamlessly: frosted-glass surfaces, the
  established spacing rhythm (20px panel gaps), the accent palette, border/radius tokens,
  and typography of `frontend/style.css`. A new element that looks bolted-on is an
  incomplete task.
- **"IT LOOKS WRONG" IS A VISUAL BUG — CAPTURE IT AND LOOK AT IT (user mandate):** a visual
  complaint ("it looks bad", "it doesn't look great", "it's not doing X") is a BUG, and it
  is diagnosed the same way any other bug is: get evidence, look at it, name the defect.
  Do not reason about what it probably looks like. Do not fix it from the source code
  alone. **The AI CAN see images.** `read` on a `.png`/`.jpg` renders it. Capture frames
  and screenshots, actually open them as images, and describe what you really see — never
  infer the visual state from the source code or from a passing check.

## 10a. Log file hygiene

- When diagnosing app issues, AUTOMATICALLY read `dist\dashboard.log` (source mode:
  `dashboard.log` in the project root) BEFORE asking the user for evidence — it usually
  contains the answer.
- **MUST clear/rotate the log after a confirmed fix or at a clearly labeled milestone.**
  The log is a diagnostic tool, not an archive — once the issue is resolved and verified,
  the old log only confuses future AI sessions and fills the context window. Clear it
  proactively; if the problem recurs, a new log will capture it.
- Never delete a log that documents an unresolved problem.

## 10b. Logging — annoyingly thorough, plain English

Backend and frontend code must log extensively so failures are diagnosable from logs alone:
- Log every significant action with actual values (names, counts, IDs, costs) — not just "done".
- Comparisons must ALWAYS show both sides: "expected X, but found Y".
- On failure, log exactly what was seen (what was found, how many items, what values) so
  the failure is diagnosable from the console/log alone.
- Plain English messages, prefixed by the component speaking (e.g. `[PodManager]`,
  `[ComfyClient]`, `[Dashboard]`).
- Repeating polls/ticks log only on CHANGE or completion, not every tick.

## 10c. Concise completions — the final message is the RECEIPT, not the work (user mandate)

The final completion message is the RECEIPT, not the work. The goal is to cut output-token
cost WITHOUT reducing the quality of the work or the user's ability to understand what
happened, why, and how it was fixed. **The completion must still answer, in plain English:**
1. What happened (the bug/defect, in user-visible terms).
2. Why it happened (the root cause, one or two sentences).
3. What changed (the files/functions, in a short table or list — enough to see the scope, not a code dump).
4. How it was verified.
5. What the user must do to verify (plain-English manual test steps).
6. The harness offer (never auto-run).

**What the completion must NOT do:** dump log lines the user can read in `dashboard.log`
(reference them by line number instead); repeat information already stated earlier in the
conversation; include the full text of code diffs (describe the change in one sentence per
file and let the commit message carry the detail); write a multi-thousand-word essay when
300–500 words answer all six points.

## 11. Documentation

- Keep `plans/plan.md` updated ONLY when architecture decisions change (design notes, not
  per-task implementation plans — those live in the chat via §7a).
- **AI INSTRUCTION FILES CARRY NO CHANGELOG AND NO VERSION HISTORY IN THE BODY (user
  mandate):** the title line may carry a version, but the body must never act as a version
  tracker — no "(v2.1 — CRITICAL)", no "(preserved from v2.0)", no "(REMOVED in vY)". A rule
  that no longer applies is DELETED, not annotated as removed; a rule that changed is stated
  as the current behavior, not as a diff against an old version. This applies to every file
  the built-in AI reads (`backend/assistant_knowledge.md`, `backend/assistant_guidelines.md`,
  and their dist copies).
- Update this file whenever new standing rules are agreed with the user (and push that change too).
- **AI reference manual sync (user mandate):** whenever a modification is relevant to the
  built-in AI assistant — new API facts, pricing/deploy behavior, workflow changes,
  settings, or limitations — update `backend/assistant_knowledge.md` in the SAME task so
  the assistant never answers from stale knowledge.

## 12. Automatic post-task self-review (mandatory)

Whenever you complete a task, automatically look back through the conversation and analyze
your own behavior and performance:
1. Were modifications made efficiently and effectively? Did anything require rework, retries, or extra round-trips?
2. Did your behavior deviate from what the user expected? Did anything cause confusion?
3. If you had difficulty with ANYTHING, adjust THIS rules file in the same task so it does
   not happen again — add a rule under §12.1, tighten an existing one, or record a new
   known fact / post-mortem in `LESSONS.md`.
4. Report briefly in the completion summary: what was reviewed, what (if anything) was
   changed in these rules, and what remains uncertain for future sessions to watch.
5. **MEASURE (mandatory):** end the review with ONE `MEASURE:` line carrying the REAL
   numbers from the user's pasted usage block — steps, input, cache-read, cache-write,
   output, reasoning, cache-hit rate and dollars — then one sentence on what went well and
   one on what to change. The same numbers go into the ledger entry in §25.3. NEVER invent
   or estimate them; if the user has not pasted a usage block, ASK for it and say the
   MEASURE is pending. A review without the MEASURE line is incomplete.

### 12.1 Rules added by retrospectives (newest last)

The close-out script (§25.4) appends a rule here when a retrospective decides one is
needed. Keep each entry one numbered line naming the behavior and the evidence date.
1. **A PORTED BEHAVIOR'S MST SCRIPT IS DEAD WEIGHT ONCE THIS FILE CARRIES THE BEHAVIOR - delete the script in the same task instead of leaving a second copy to drift.**
2. **WHEN MERGING A PORTED RULE, RE-READ EVERY CROSS-REFERENCE THAT NAMED THE OLD BEHAVIOR - a merged rule that contradicts its own callers silently breaks the workflow (the §22/§23 commit-vs-report mismatch)**
3. **a live-download auth decision on the pod must match the raw link AND the resolved HF/Xet CDN domains, and the Krea-2 VAE rule is fixed in the knowledge file and the video VAE's library record**
4. **VERIFY THE EXE BUILD TIME + THE BUNDLED KNOWLEDGE BEFORE BLAMING A STALE BUNDLE - a repeated rule failure can mean the rule exists everywhere but is ignored, requiring an instruction-first fix (a pick-time rule + a fetch-render warning), never a rebuild**
5. **WHEN THIS SHELL STRIPS $ VARIABLES FROM INLINE POWERSHELL - never inline $_ or $var in a bash(powershell) call (the wrapper removes them and the command fails to parse); use the read/grep tools, or write a temp .ps1 file and run it with powershell -File, from the FIRST attempt**
6. **REUSING A RUNNING POD DOES NOT SKIP MODEL SETUP: every enqueue job must carry the full model set (diffusion+text_encoder+vae+loras) even on a reused pod, and a 409 missing text_encoder/vae is fixed by add_model+retry, never by searching**
7. **A LEVER BUMP DOES NOT FIX A WORDING-DRIVEN TRAIT - prove it from the logged per-job strengths first (2026-12-01: breast 3.0 small, 2.5 best).**
8. **NEVER run inline python -c through bash(powershell) when the code contains \/\$-variables or quotes - the wrapper strips them (repeat of rule 12.1#5, seen again 2026-11-21 when two schema dumps silently emptied every \$\ field); write the code to a temp .py and run it with the venv python from the FIRST attempt**
9. **COMMIT-SCOPE DISCIPLINE (2026-11-21): commit only the files your task touched - stage explicit paths, never git add -A, so the close-out or any commit can never sweep the user's unrelated uncommitted WIP (kilo.json, .kilo/kilo.jsonc, backend/assistant.py, frontend/app.js, backend/open_questions.json)**
10. **VERIFY-MARKER REWORDING + BUILD FOLLOW-UP: when any edit rewords text quoted by verify_built_exe.py, keep the marker substring contiguous or update the marker in the same pass (a reworded CONFIRMED-REALISM-LoRA line failed the bundle verify); after a background-process build monitor hits its line cap, follow up with status/logs - a second monitor call starts a second concurrent build that collides on the _internal flatten (Access is denied) (2026-11-21)**
11. **OUTPUT THE NEW-CHAT CONTINUATION PARAGRAPH INSIDE ONE FENCED CODE BLOCK (a three-backtick text fence) so the user copies it in one click, never as plain prose (user mandate 2026-11-24).**
12. **SET A CONCURRENT WRITER HUNK ASIDE MECHANICALLY, NEVER BY RE-TYPING IT: when a file you must commit is entangled with another writer uncommitted WIP (seen live 2026-11-24: a MiniMax image-to-video hunk inside backend/assistant.py beside your own edits), build the clean file by splicing HEAD lines above the foreign hunk with the working copy lines below it (back the working file up first), commit only your files, then restore the working copy byte-for-byte - do NOT re-type the other writer text and do NOT git add -A.**
13. **IN THIS ENVIRONMENT background_process monitor KILLS A MULTI-MINUTE BUILD AT ~30s - run builds with start plus persistent:true and redirect output to a log, then check status/logs; never re-run monitor after a kill and never start a second build (2026-11-24, seen live 3x).**
14. **NEVER ISSUE AN EDIT WHOSE SEARCH AND REPLACE DIFFER ONLY BY WHITESPACE - re-read the region and confirm the newString truly contains the intended new line before issuing (seen live 2026-11-24: an attachBatchApply edit landed as a trailing-newline-only change and did not add the call).**
15. **THE CLOSE-OUT --files LIST IS STAGED AND COMMITTED - pass only paths whose current working copy is entirely your own (or omit --files); a code file another session may be editing will sweep their uncommitted hunks into the retrospective commit (seen live 2026-11-24).**
16. **WHEN EDITING A DEEPLY-INDENTED PROMPT OR MARKDOWN BLOCK, DUMP THE EXACT BYTES FIRST (ascii) - never guess leading whitespace; for a whole-block rewrite use a tiny script that slices by line index or reuses the file's own indent, so no long line is retyped and no truncated line is lost (seen live 2026-11-24).**
17. **BUILD ONCE, AFTER THE LAST EDIT — STARTING THE BUILD BEFORE THE FINAL EDIT FORCES A SECOND BUILD AND THE STALE-BUNDLE GATE THEN FAILS ON A MARKER THAT QUOTES THE TEXT YOU JUST REWORDED (seen live 2026-11-24: three builds in one task for one feature). Before starting: (a) grep `scripts/verify_built_exe.py` for every string you reworded and update the marker in the SAME pass, (b) py_compile + node --check, (c) then start the build. A "1 MARKER MISSING — STALE BUNDLE" result usually means the BUILD IS FINE and a MARKER is stale — read the named marker before deleting `build/`.**
18. **A BUILD THAT ENDS WITH "RESULT: N MARKER(S) MISSING" IS A STALE MARKER, NOT A BROKEN BUILD, AND A KILLED BUILD IS A FULL RESTART — never edit while a build runs (each late edit means killing it, which wastes the whole analysis), and never delete `build/` before reading which marker failed (seen live 2026-11-24: three builds for one feature because of a reworded marker and edits made after the build started).**
19. **WAIT FOR THE BUILD, DO NOT SLEEP ON IT (user decision 2026-11-24): after `background_process start`, run ONE blocking shell command that watches the build log until the terminal `RESULT:` line appears (or the exe timestamp changes) and then prints that tail — it returns the moment the script finishes, so the next step starts immediately; never guess a fixed sleep and never re-poll `status` repeatedly.**
20. **When a helper decides whether a video clip FITS a GPU, count EVERY model that stays resident while sampling (text encoder and VAEs too) plus the clip working set plus headroom - never compare against a fit test that silently omits them (seen live 2026-11-24: a 15s H3 clip 'fit' a 48GB card that it then thrashed for over 120s).**
21. **WHEN ADAPTING A GRAPH TO A POD'S NODE SCHEMA, A GROUP ENTRY'S TEMPLATE IS NOT PROOF THAT ITS SLOT INPUTS ARE ACCEPTED - require the slot name itself to appear in the schema; otherwise fall back to the proven graph shape (seen live 2026-11-24).**
22. **A ONE-STATEMENT ANCHOR LIKE `refreshQueue();` CAN MATCH A DIFFERENT FUNCTION'S BODY - include the surrounding line or the next statement so the match is truly unique, then grep the landed line number to confirm WHICH function received it (seen live 2026-11-24: an init wiring block landed inside `queueManualEnqueue` and would have added duplicate listeners on every queue action).**
23. **WHEN A USER ASKS TO SEPARATE GENERATION UI FROM THE CHAT, MOVE THE EXISTING PLAN, GENERATION AND RESULT CARDS INTO A SIDE PANEL AND LEAVE THE QUEUE AND ALL OTHER PANELS BEHAVING EXACTLY AS BEFORE - do not invent new Pod or Latest panels (seen live 2026-11-24).**
24. **NEVER KILL A RUNNING APP WHILE A POD IS UP TO FREE A BUILD LOCK - the exit failsafe terminates the paid session; wait for the user to close the app, then rebuild (seen live 2026-11-24).**
25. **A BLOCK KEYED BY A GENERATED LINE MUST KEEP THAT EXACT LINE ON EVERY REWRITE, AND THE GENERATED STAMP MUST BE UNIQUE** - an update that rebuilds a report block must reuse its original heading verbatim, and the stamp must be second-granular with a numeric suffix on a tie; otherwise edit/delete silently address the wrong block and the blocks glue together. Caught by the new reports store's own selftest before the build (2026-11-24).
26. **WHEN A GRAPH REWRITE REPLACES A NODE CLASS, CONVERT EVERY NODE OF THAT CLASS AND RE-WIRE EACH ONE'S OWN LINKS - a long-video graph holds one reference node per segment; converting only the first leaves the rest with the rejected input and the last one fails (seen live 2026-11-24).**
27. **WHEN ADDING A BUILD-VERIFY MARKER, PROVE THE EXACT STRING IS A CONTIGUOUS LITERAL SUBSTRING OF THE SOURCE BEFORE BUILDING - a marker quoting a comment whose wording sits between the phrase and its closing paren false-failed the gate and cost a whole extra rebuild, and an f-string fragment is never a reliable marker (seen live 2026-11-24).**
28. **WHEN A FEATURE NEEDS A COMPANION BINARY (e.g. ffprobe beside ffmpeg), NEVER assume it exists beside the binary you already use - derive the value from that binary itself (ffmpeg prints Duration to stderr) or probe for the companion and fall back cleanly; a silently-skipped feature is a defect (seen live 2026-11-24: the audio join fade was skipped because ffprobe was not installed).**
29. **WHEN A PANEL'S WIDTH OR POSITION DEPENDS ON WHETHER ANOTHER PANEL IS VISIBLE, HANDLE EVERY STATE (hidden/empty vs open) - an unconditional width breaks the no-panel state (seen live 2026-11-24: the chatbox was narrowed always, so it sat off-center with no panels and needed a second edit + rebuild).**
30. **WHEN THE AI INVENTS A MODEL FILENAME WHOSE URL 404s, THE AUTO never-again ENTRY CAN HIDE A WHOLE MODEL-FAMILY ROUTE - name the real file in the knowledge file AND clear the bogus entry in the same task (seen live 2026-11-25: krea2_vae.safetensors / ae.safetensors blocked the Krea-2 VAE route).**
31. **A RULE THAT MAKES THE AI CLASSIFY OR LABEL AGAINST A KNOWLEDGE POOL FORCES THAT POOL INTO THE CONCEPT CONTEXT - any label-each-item-against-the-pool requirement is a leak vector; remove the classification, not the pool.**
32. **A build-verify marker is validated only against its OWN module's constants - put a marker in the module that holds its string (context_fetchers strings belong in the backend.context_fetchers block, never backend.assistant), and when you split or reword a source line, re-anchor every marker that spanned it (seen live 2026-11-25: two markers failed a build that was actually fine).**
33. **A FULL-RESOLUTION IMAGE PER GALLERY TILE IS A CPU AND LATENCY TRAP - serve a small cached thumbnail for every tile and page the grid; keep the full file for the viewer only (2026-11-25).**
34. **A MODEL+ENDPOINT SELECTION THAT LIVES ONLY IN MEMORY RESETS TO AUTO ON RESTART AND RACES THE FRONTEND RESTORE - persist it to the ONE data store and load it at startup so the first message cannot go out on an unselected provider (2026-11-25).**
35. **A HEAVY SCAN OR RESIZE MUST RUN OFF THE EVENT LOOP AND ONLY WHEN ITS VIEW IS VISIBLE - an async def handler doing CPU or IO work freezes every other request (2026-11-25)**
36. **AI-BEHAVIOR LOGS STORE REASONING IN FULL ON EVERY ROUND - never cap it and never log only the final round; a cap hid the reasoning that dropped a required physique LoRA (2026-11-25).**
37. **CLEAR THE BUILD LOG (or wait for it to be rewritten) BEFORE WATCHING FOR THE TERMINAL RESULT LINE, and do not start a rebuild until every agreed scope item is implemented - a rebuild mid-scope forces a second build.**
38. **BEFORE STARTING A BUILD, CHECK background_process list FOR A BUILD ANOTHER SESSION IS RUNNING ON THE SAME REPO - a parallel persistent build can delete and recreate the exe mid-task and collide on the _internal flatten (seen live 2026-11-25); never start a second concurrent build.**
39. **AN AI-FACING RULE THE MODEL IGNORES IS USUALLY IN THE WRONG PLACE: backend/assistant.py SYSTEM_PROMPT/ACTION_INSTRUCTIONS is DEAD CODE (the Tier-0 redesign replaced it with TIER0_SYSTEM_PROMPT + TIER0_SYSTEM_PROMPT_TAIL + fetched knowledge/guidelines). Before re-wording a rule the model keeps ignoring, confirm the constant is actually SENT and prove the model output changed (seen live 2026-11-26: the post_title mandate sat in dead ACTION_INSTRUCTIONS and appeared 0 times in 272 plans; moving it to the Tier-0 action spec fixed it).**
40. **NEVER USE A SHORT/AMBIGUOUS ANCHOR LIKE `        ]` OR A BARE CLOSING BRACKET AS AN EDIT oldString - verify the anchor is UNIQUE with a grep FIRST, and for a REMOVAL include the full block plus the following line as context (seen live 2026-11-26: an inverted `oldString`/`newString` pair on a lone `]` inserted a bootstrap block into `create_pod` and broke a list comprehension; it compiled only after a manual repair). When the intent is a REMOVE, the newString must be SHORTER than the oldString.**
41. **AN AI-FACING RULE THE MODEL STATES BUT DOES NOT EXECUTE NEEDS A WRITE-OUT/STRUCTURE REQUIREMENT, NOT JUST A STATEMENT OF THE RULE - the agent named '6 concepts per image = 30' then wrote only five and claimed to do the rest 'mentally'; the fix required each image's six concepts written one line each with a discard line and forbade doing it mentally (2026-11-26).**
42. **NEVER BUILD A HIDDEN-BY-DEFAULT UI WIDGET WITHOUT GUARDING ITS RENDER ON VISIBILITY - a hidden thumbnail strip that still built an <img> per library item made the browser fetch ~1485 previews and starve the newest image; guard the render on the visible flag, build only a window around the current item, and always set loading='lazy' BEFORE src (loading is ignored if set after src) (seen live 2026-11-26).**
43. **A PREFERENCE THE AI MUST DRAW AT SEASONING TIME MUST BE IN THE SEASONING ROUND'S FETCH SET - a fixed section list silently hides any [OCCASIONAL] item stored elsewhere (seen live 2026-11-26: the jewelry line in 'Subject & anatomy priorities' needed an explicit 'follow my jewelry preferences' nudge); fetch ALL tagged preference lines in one fetch (guidelines_essential + guidelines_occasional), never a hardcoded section list.**
44. **WHEN A RULE THE MODEL UNDERSTANDS IS STILL SKIPPED, LOOK FOR A CONFLICTING RULE TO EXEMPT (brevity/speed/write-once) BEFORE REWORDING IT AGAIN; and for a multi-step reasoning requirement, make it an ORDERING prerequisite (you may not state X until Y is written), not just a statement (2026-11-26).**
45. **ON ANY 'did not become ready' POD FAILURE, READ THE POD-SIDE LOG FIRST (dist/pod_logs/<pod>/.../comfyui.log or bootstrap.log) - the app-side message only says 'not ready', the pod log names the exact cause (seen live 2026-11-26: an old-PyAV ImportError). AND a spawned subprocess's exit must always log its last lines (a fast trainer failure was silently swallowed; seen live 2026-11-26).**
46. **PUT A NEW AGENT ACTION IN THE LIVE TIER-0 ACTION LIST AND NEW KNOWLEDGE UNDER A '## N' HEADING - text added to ACTION_INSTRUCTIONS or as a plain list item is invisible to the model (seen live 2026-11-26).**
47. **WHEN A CUSTOM-NODE PACK READS A MODEL FROM ITS OWN FOLDER, VERIFY THE FOLDER IN THE PACK'S SOURCE BEFORE WIRING IT - ReActor reads inswapper from models/insightface but reswapper from models/reswapper; the wrong folder fails at the node with 'Model file not found' (seen live 2026-11-26).**
48. **WHEN FIXING AN AI-BEHAVIOR RULE, WRITE IT IN THE LIVE TIER0_SYSTEM_PROMPT (or the fetched knowledge/guidelines) AND PROVE IT REACHED THE MODEL with a build-verify marker - never ACTION_INSTRUCTIONS/SYSTEM_PROMPT, which are dead code; a fix that never reached the model is not a fix (2026-11-26, second occurrence of trap 39).**
49. **A NEW AGENT ACTION NEEDS A FRONTEND applyAction HANDLER (AND AN EMIT PATH) - an action the AI emits but the frontend cannot apply fails SILENTLY (Approve/Approve All logs 'Unknown action type: X' and nothing happens); the fix is a frontend case that calls the matching API, and for a paid action prefer emitting it as a one-step app-plan so it reuses the working plan/approve path (seen live 2026-11-26: train_lora).**
50. **WHEN A GATE REQUIRES A PIECE OF LIVE STATE BEFORE A PAID ACTION, REQUIRE IT ANYWHERE IN THE TURN, NOT AS THE LAST ACTION - requiring last false-rejects a valid plan that fetched the state then fetched something harmless (seen live 2026-11-27).**
51. **A REPORT'S FIX IS NOT DONE UNTIL ITS STATUS IS FLIPPED - the SAME task that implements a report's fix MUST change that report's `Status:` line to `PENDING VERIFICATION` (or `TRACKING` when the block carries `Track After Fix: yes`), and before ending the task RE-READ `dist/Reports_to_make.md` and confirm no report whose fix just shipped is still `OPEN` (seen live 2026-11-27: the "Opening attached image" fix shipped on 11-27 with the code comment "user report 2026-11-27" yet its block still read `OPEN`).**
52. **WHEN A STRING LOOKUP IN A BUILT ARTIFACT REPORTS MISSING, PROVE THE WALKER RECURSES INTO NESTED TUPLES BEFORE BELIEVING IT - a list-of-tuples compiles its inner tuples as tuple constants that a one-level walk skips (seen live 2026-11-27).**
53. **WHEN A USER ASKS TO REMOVE AN AI-BEHAVIOR BIAS THAT EXISTS FOR A REASON, DECOUPLE THE UNWANTED EFFECT FROM THE PROTECTED MECHANISM INSTEAD OF DELETING THE RULE - keep the part that prevents the real failure (for example head-in-frame anti-crop) and remove only the side effect that caused the bias (2026-11-27).**
54. **A DELIBERATE POD STOP MUST BE DISTINGUISHABLE FROM A REAL FAILURE - record a terminate timestamp on the pod manager and check it in every self-correct path (generation queue + agent loop) so an intentional stop never triggers the AI fix loop (2026-11-28).**
55. **A RETRY OR RE-RUN OF A FAILED LAUNCH MUST CLEAR THE FAILED RUN'S QUEUED JOBS AND FREEZE ITS CARD BEFORE RE-RUNNING THE PLAN - the generation queue persists across pod terminations, so a naive re-run double-enqueues every job and the stale ones then fail (seen live 2026-11-28).**
56. **WHEN A USER HANDS OVER A LONG PREFERENCE LIST TO RECORD, VERIFY EVERY ITEM LANDED AS AN EXPLICIT NAMED ITEM - never generalize a specific detail away or silently drop an item, and give any item the user wants VOLUNTEERED its own [OCCASIONAL] line rather than only an exception inside an [ESSENTIAL] rule (2026-11-28).**
57. **AN ITEM THE USER WANTS ON EVERY IMAGE MUST BE AN ESSENTIAL LINE - OCCASIONAL means the model may draw none; when such a mandatory item must be chosen at RANDOM rather than to fit the scene, say so explicitly as the one exception to the fit-the-scene rule**
58. **AFTER ANY MULTI-BLOCK EDIT BATCH NEAR A BUILD-VERIFY MARKER SOURCE LINE, PROVE THE MARKER STRING SURVIVED IN git diff BEFORE BUILDING - a splice that eats an adjacent line surfaces only as a STALE BUNDLE after the build (seen live 2026-11-29).**
59. **59. WHEN A USER ASKS FOR ONE GENERALIZABLE RULE, STATE THE PROCESS PRINCIPLE - never enumerate content options and never add a quota; enumeration and quotas cause closed-minded behaviour and get rewritten (2026-11-29).**
60. **DEFINE EVERY BASH VARIABLE AT THE TOP OF A GENERATED SCRIPT BEFORE ANY USE - with set -u one undefined variable aborts the whole setup silently (seen live 2026-11-29: pods sat at 'Preparing pod', zero downloads)**
61. **NEVER MAKE A BOOTSTRAP'S pip WAIT FATAL AND NEVER GATE THE PERSISTENCE MARKER ON pip - a pip failure then exits after the downloads, the volume is never marked, and every later pod re-downloads everything (seen live 2026-11-29)**
62. **ON A FAST-BOOT DC HOP RETIRE THE VOLUME PER DC AND REUSE IT - deleting it discards already-downloaded models and forces a full re-fill (seen live 2026-11-29)**
63. **DEDUPE REPEATED IDENTICAL EVENT TRIALS PER SESSION BEFORE THEY REACH A SCORE - hundreds of trials from one short availability drought destroyed a DC score (seen live 2026-11-29)**
64. **TAKE PROVIDER IDENTIFIERS FROM THE PROVIDER'S OWN ERROR OR CATALOG, NEVER FROM MEMORY - an invented data-center list made every volume creation fail (seen live 2026-11-29)**
65. **A USER'S CORRECTION OF A STATEMENT YOU MADE IS NOT AN INSTRUCTION TO CHANGE BEHAVIOR - do not ship an unrequested redesign in response to a clarification (seen live 2026-11-29: adaptive cycles replaced a design the user had specified)**
66. **WHEN THE BUILD VERIFY REPORTS MISSING MARKERS, GREP THE CURRENT SOURCE FOR EVERY FAILING STRING BEFORE ANY SECOND BUILD - re-anchor (or remove) stale markers, then re-run verify_built_exe.py against the existing exe to prove the bundle is fine (2026-11-30: 5 stale markers, no rebuild needed).**
67. **A DESTRUCTIVE SCRIPT OVER USER DATA MUST DEFAULT TO PREVIEW, USE THE RECYCLE BIN, PROTECT FAVORITES FROM EVERY SOURCE, AND RE-VERIFY THEM AFTERWARDS (2026-11-30).**
68. **MESSAGE TIMES ARE UTC AND THE MACHINE IS LOCAL CST - a log timestamp that looks hours stale can be minutes old; check the machine clock against the Z time before declaring a process a zombie or a log stale (seen live 2026-12-01: the running app was called a 6-hour-old leftover seconds after the user had been using it)**

## 13. External identifiers — verify before relying on them

- NEVER invent or guess external identifiers: docker image tags, model download URLs, API
  field names, auth header styles, file names in external repos. Each of these has caused a
  real failure in this project.
- Verify against the live service or a published spec FIRST (probe requests, OpenAPI
  specs, the provider's own console). Record every verified fact in `LESSONS.md` KNOWN
  PROJECT FACTS so it never has to be re-diagnosed.
- When the live API rejects a request, its error message usually names the correct field
  ("Did you mean ...") — probe iteratively until the request validates.
- **HANDOFF CLAIMS ARE NOT FACTS (seen live):** a claim in a previous session's continuation
  paragraph is a PRIOR SESSION'S GUESS, not a verified fact. Before repeating ANY specific
  claim from the handoff (token lengths, API field names, URL formats, enum values), verify
  it against the live service or the actual data FIRST. When in doubt, test it empirically
  (a whoami call, a HEAD request, a length check) before telling the user.

## 14. API contract changes — update every caller in the same task

- When a function's return shape or a payload structure changes, search for ALL
  callers/consumers (frontend and backend) and update them in the SAME edit. The assistant
  reply-shape change that broke the dashboard chat is the canonical example.
- Make frontend consumers defensive anyway (`Array.isArray(res.actions) ? ... : []`) so
  version skew between app instances never crashes the UI, and render error messages with
  `err?.message || String(err)` so "[object Object]" can never appear.

## 14a. NEW BEHAVIORS NEED USER APPROVAL — AND A SINGLE COMMIT (user mandate)

- The next AI may NOT add a NEW user-visible behavior without the user's approval: propose
  the addition in the chat with the rationale, get a yes, then implement.
- Implement a new behavior (and any rule/code it touches) in a SINGLE commit. Two separate
  commits for one behavior = incomplete.
- A behavior the user has approved belongs in `Mods_to_make.md`'s `To verify:` (the user
  moves it there) and in `backend/assistant_knowledge.md` if the built-in assistant must
  know it — never left as an undocumented one-off.

## 15. Secrets never enter logs

- Never log payloads, scripts, or request bodies that may contain tokens/keys. Pass secrets
  via environment variables (pod env vars, not embedded script text) and run every logged
  API error through a redaction helper (`_redact()` in runpod_manager).
- If a log ever does contain a secret: clear the log immediately after capturing the
  diagnosis, and advise the user to rotate the exposed token.

## 16. Test scripts with special characters go in temp files

- Inline `python -c "..."` tests break when the code contains backticks, quotes, or shell
  metacharacters (this failed twice). Write a temporary test file in `scripts/`, run it,
  verify, then delete it in the same task.

## 17. Context-window management — handoff via a paste-ready paragraph (no handoff file)

- The AI cannot see an exact token meter or API request latencies, but it CAN detect the
  symptoms of a filling context window: a very long conversation with many large tool
  results, its own responses becoming slower or truncated, and repeated re-reads of the
  same files. When these symptoms appear, PROACTIVELY suggest starting a new chat — do not
  wait for the user to notice slowness.
- **Suggest, never auto-transfer:** detecting the symptoms only triggers a SUGGESTION to
  the user. The handoff happens ONLY if the user approves.
- **User-initiated handoffs:** if the user asks to start a new chat at ANY time — with or
  without symptoms — run the §17b procedure immediately and stop making further modifications.

## 17a. New-chat startup mode (mandatory)

- Every NEW chat in this project MUST plan first: read this rules file, and if the user's
  opening message is the paste-ready continuation paragraph from the previous chat, continue
  from it; produce a planned todo list BEFORE making any code edit. Kilo has no
  "Architect mode" or "Code mode" switch — the plan lives in your reasoning and in
  `todowrite`, and you implement only after the plan is clear. No code edits in a fresh
  chat until the plan exists.

## 17b. "New chat" — the STOP rule and the paste-ready paragraph (user mandate)

When the user types **"New Chat"** (or "new chat", "start a new chat", or an
unmistakable equivalent) at ANY point during a conversation, the AI MUST:

1. **STOP ALL NEW TASK WORK IMMEDIATELY.** Stop implementation, edits, tests, builds,
   commits, searches, and every other task in progress. Do not start or continue any other
   work. The phrase signals THE END OF THE CURRENT TASK; the §25 close-out in item 5 is the
   ONLY remaining action.
2. **WRITE ONE DETAILED, PASTE-READY CONTINUATION PARAGRAPH** in the chat, for the NEXT
   conversation. **IT MUST BE OUTPUT INSIDE ONE FENCED CODE BLOCK** — open with a line that
   is three backticks followed by the word text, close with a line that is three backticks —
   so the user can select and copy the WHOLE paragraph in ONE action. NEVER output the
   paragraph as plain prose, never split it across several paragraphs, and never let it wrap
   as free text outside the block (seen live 2026-11-24: a prose hand-off was hard to copy
   cleanly). It must be self-contained and precise enough that a fresh AI can continue
   without reading this conversation. Include:
   - the original goal and the exact scope;
   - every file changed or still to change, with the specific functions / anchors touched;
   - what is DONE and verified (with the exact commands and their results);
   - what is IN PROGRESS or NOT STARTED, in order;
   - every decision, assumption and ambiguity that still matters;
   - any blockers, failed attempts, and the reason they failed;
   - the exact next action to take first;
   - any user approval or constraint that still applies.
3. **DO NOT START ANY NEW TASK WORK** after writing that paragraph. The paragraph is the
   hand-off for the NEXT task; the close-out in item 5 is the receipt for THIS one, not new
   work.
4. **DO NOT LOSE UNCOMMITTED WORK SILENTLY.** If files are already modified, say so plainly
   in the paragraph (which files, and that they are uncommitted) so the next session knows
   the working tree is dirty.
5. **THE CURRENT CONVERSATION'S CLOSE-OUT STILL HAPPENS (§25).** "New Chat" hands off the
   NEXT task; it does NOT cancel the conversation that just ended. The AI MUST still ASK for
   this conversation's tokens and price, write the ledger entry from the numbers supplied,
   write the dated entry in `LESSONS.md`, the one-line TOP TRAPS entry, and any §12.1
   tightening. These belong to the ended conversation, not to the next task. A completion
   that ends with the hand-off and no lessons write is INCOMPLETE.
6. **THE BOUNDARY IS STICKY — A LATER "CONTINUE" DOES NOT REOPEN THE DEFERRED TASK.** Once
   the user has said "New Chat" (or "in a new chat"), the deferred task is OUT OF SCOPE for
   the rest of THIS conversation. A later "Continue", "go ahead", "proceed", "do it", "run
   it", or any similar word in the SAME conversation does NOT authorize starting the deferred
   task, and the AI MUST NOT run any read-only diagnosis, file read, script, or tool call for
   it. The only permitted actions after the boundary are: the hand-off paragraph, the §25
   close-out, and answering questions about the hand-off. If the user wants the deferred task
   done in the current conversation, they must say so explicitly ("do it in this chat",
   "forget the new chat", "run it here"); absent that, the AI restates that the task is
   deferred and stops. A "new chat" request is a SCOPE BOUNDARY, not a task instruction.
- This rule takes precedence over ALL other rules. "New chat" = session end, period.

## 18. Known project facts — READ THEM FROM `LESSONS.md`

The verified reference facts of this app (RunPod REST API shapes, Civitai API, boot
progress/port 8189, LoRA wiring, the preference-guidelines system, the build-verify
markers, and the behavioral constraints on the built-in AI's instructions) live in
**`LESSONS.md` → KNOWN PROJECT FACTS**. Read the relevant facts before touching a feature
(§6a routes you to them). Add a new verified fact there, never inline in this file, so this
auto-loaded file stays short. Two behavioral constraints are load-bearing enough to restate
here and are ALSO enforced in `LESSONS.md`:
- **`dist/assistant_guidelines.md` IS LIVE USER DATA — NEVER OVERWRITE IT WITH THE TEMPLATE
  (seen live):** `backend/assistant_guidelines.md` is the BUNDLED TEMPLATE (seeded into the
  data dir only on FIRST run); `dist/assistant_guidelines.md` (next to the exe) is the
  USER'S LIVE guidelines file holding everything the AI has learned. A blanket copy
  `copy backend\assistant_guidelines.md dist\assistant_guidelines.md` DESTROYS the user's
  accumulated taste knowledge. When the meta-guidelines change, apply the SAME targeted
  edits to BOTH files and preserve the learned sections. The KNOWLEDGE file IS a pure
  mirror, so copying `backend/assistant_knowledge.md` to `dist\assistant_knowledge.md` is
  safe — but VERIFY first with a diff (a file is a mirror only when it has NO lines unique
  to the dist copy).
- **NO EXAMPLES IN AI-FACING INSTRUCTIONS (user mandate; NO EXCEPTIONS):** NEVER include ANY
  example of ANYTHING in any text the built-in AI reads (the Tier 0 prompt in
  `backend/assistant.py`, `backend/context_fetchers.py` catalog/request-type text,
  `backend/assistant_knowledge.md`, `backend/assistant_guidelines.md`, and their dist
  copies). This includes example scenes, concepts, themes, model choices, values, AND
  mechanical FORMAT examples (JSON plan/fetch/action shapes, filled-in samples, "e.g. X"
  illustrations) — the "mechanical format examples are allowed" exception is REVOKED. ANY
  concrete example ANCHORS the model: the same few examples return forever, and a format
  sample gets COPIED instead of the rule being followed. State every requirement as a RULE
  or a SPECIFICATION in prose — describe the required structure, never illustrate it with a
  filled-in instance. The user's own taste seeds in `assistant_guidelines.md` are USER
  DATA, not AI examples, and stay (but any illustrative parenthetical inside them is removed).
- **REASONING MODELS CONSUME THE WHOLE `max_tokens` BUDGET (seen live):** the active
  OpenRouter model is a REASONING model — a short-output request with a tiny `max_tokens`
  spends every token on reasoning and returns empty content (`content=null`,
  `finish_reason="length"`), so the answer is never emitted and the parse crashes ("list
  index out of range"). Give any short-output request a GENEROUS `max_tokens` (200+) so
  reasoning + the answer both fit, and always guard a `splitlines()[0]` against empty content.

## 19. Test harness behavior (user mandate 2026-09-20)

The Playwright UI test harness lives in `scripts/test/` (mirrors the MST harness: spawn the
real app → tail dashboard.log → drive the actual UI via WebView2 CDP → plain-English
PASS/FAIL report). Run it with `.\venv\Scripts\python.exe scripts\test\run.py [case-name]`;
cases live in `scripts/test/cases/`. The `ai_agent_generate` case sends the exact prompt
from `CRD_TEST_PROMPT` (default: the user's explicit-content test prompt) and enforces a
hard timeout from prompt send (`CRD_TEST_TIMEOUT_MIN`, default 5).

### 19.1 How the harness is built (design)

- **Files:** `scripts/test/harness.py` (spawn the app, tail `dashboard.log` with a
  `LogWatcher`, run cases, write `scripts/test/results/last-run.txt` + `.json`),
  `scripts/test/helpers/app_driver.py` (Playwright driver), `scripts/test/cases/*.py` (each
  exports `name`, `setup`, `teardown`, `checks=[{name, fn}]`), `scripts/test/run.py` (entry point).
- **Spawn:** prefers the packaged exe `dist\ComfyRunPodDashboard.exe`; falls back to source
  (`venv\Scripts\python.exe desktop_app.py`). If port 8777 is already in use, the harness
  KILLS the running app (taskkill by image name — the app's exit failsafe fires pod
  termination, the $0-idle guarantee) and waits for the port to free before spawning its own clean instance.
- **Driver modes:** (A) WebView2 CDP — launch the app with
  `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9334 --remote-allow-origins=*`
  and attach via `chromium.connect_over_cdp` (NOT `connect_over_endpoint` — that method does
  not exist in this Playwright version). (B) Browser fallback — a Chromium browser at
  `http://127.0.0.1:8777/` (same UI the exe serves). The report states which mode was used.
- **Log watching:** the app logs to `dist/dashboard.log` (exe) or `dashboard.log` (source).
  The `LogWatcher` tails the file (polling, Windows file-lock safe), parses
  `YYYY-MM-DD HH:MM:SS,mmm TZ [Logger] LEVEL: message`, and exposes `wait_for(substring)`,
  `wait_for_any([...])`, `dump_last(n)`.
- **The 5-minute cap** starts the moment the prompt is sent (click Send) and is the OUTER
  bound. On timeout the harness terminates the pod and FAILS with evidence.
- **EVERY HARNESS RUN GOES THROUGH `background_process` (user mandate):** a harness run is
  minutes long and the shell's `bash` call hard-caps at ~120 s regardless of the `timeout`
  value. Start the run with `background_process` `monitor` — `.\venv\Scripts\python.exe
  scripts\test\run.py [case-name]` — and read the retained output when it exits. A run
  killed at 120 s leaves the app launched and the pod billing, and a partial run is NOT
  evidence: never quote one. After ANY kill, check for a leftover app process and a
  leftover RunPod pod before doing anything else. The same rule covers a single long case:
  split the case list into under-two-minute groups rather than letting the shell kill the
  run mid-case.

### 19.2 CRITICAL WebView2 UI quirks (each caused a real failure — do not re-diagnose)

- **The assistant panel is `position: fixed` and slides in/out via the `.open` class.** When
  CLOSED it sits OFF-SCREEN at `right: calc(-900px - 40px)` but still has `display: flex`,
  so Playwright's `is_visible()` returns TRUE for a closed panel. NEVER check `is_visible()`
  to decide if the panel is open — check for the `.open` class (`#assistant-panel.open`).
- **Playwright's `page.click()` fails with "element is outside of the viewport"** for the
  panel's interactive elements (the tab button sits at the viewport edge; the send/settings
  buttons are off-screen when the panel is closed). FIX: dispatch clicks via JavaScript
  (`el.click()` via `page.evaluate`) — the app's click handlers fire normally and the
  viewport check is bypassed. The driver's `_js_click(selector)` helper does this. Use it
  for `#assistant-tab`, `#assistant-send`, `#assistant-settings`.
- **Click the SERVER approval card, not the plan card:** the agent-readonly plan card's
  "Approve Plan" button is VISIBLE despite `hidden=true` (CSS `.action-buttons{display:flex}`
  overrides the hidden attribute — fixed in `frontend/app.js` by also setting
  `style.display="none"`). The driver targets
  `.action-card:not(.agent-readonly) button:has-text('Approve Plan')` so it approves the
  server AgentLoop's plan, never the legacy client-side executor (which would run the plan
  client-side and leave the server run stuck at `awaiting_approval`).

### 19.3 Mandatory test behavior (user mandate 2026-09-20)

- **EVERY harness action needs a STRICT timeout:** no step may block indefinitely. Each
  driver call is bounded (`AppDriver._bounded` → `asyncio.wait_for`); per-step caps: panel
  open 20s, prompt send 20s, AI reply 30s, plan card 120s, approve plan 30s, approve step
  20s, UI model set 10s (best-effort), read messages 10s. The approval loop has a
  NO-PROGRESS watchdog: if no approval card appears for 60s and the run is not done, the
  case FAILS with evidence instead of waiting out the budget. Individual steps must fail
  FAST so a block is diagnosable immediately.
- **EVERY harness action logs a timestamped progress line** (`[harness ai_agent_generate
  HH:MM:SS] ...`) so a stuck step is visible in the run output, and the progress log is
  included in the failure evidence.
- **The harness ALWAYS sets the AI model to the env-file default** (`OPENROUTER_MODEL` from
  `dist/.env` for the exe, `.env` for source) via `POST /api/assistant/model`
  (authoritative — the chat request does NOT carry a model, the server's `_active_model` is
  used) + the ⚙ dropdown (best-effort), and VERIFIES the model actually used from the log
  line `[Assistant] Streaming chat to OpenRouter (model=...)`.
- **IMAGE-GENERATION HARNESS PROMPT IS ALWAYS "Create image" (user mandate):** every
  harness case that spends money on a pod (image generation) MUST send the prompt exactly
  `Create image` — never the old explicit-content test prompt. This applies to ALL present
  and future generation harnesses. `CRD_TEST_PROMPT` may still override for a deliberate
  one-off, but the DEFAULT in every generation case must be `Create image`.
- **The harness ALWAYS terminates the pod in teardown**, even on failure/timeout (the
  $0-idle guarantee), and closes the driver before shutting the app down.
- **The harness kills a running app instance before spawning its own** (see 19.1) so every
  run starts from a clean state — the AI agent's chat history is in-memory and resets on
  app restart, so a run can NEVER rely on prior state.

### 19.4 Known findings (2026-09-20, verified live)

- **The AI agent flow works end-to-end through pod creation** (prompt → plan → server
  approval → add_model → build_workflow → launch_pod → generate). The harness's final run
  passed 6/9 checks; the remaining failure is pod boot time vs the 5-min cap.
- **The blocker is pod boot time:** a cold pod needs ~3-4 min (clone ComfyUI + download
  ~18.5 GiB of models at ~450 MiB/s + pip install + ComfyUI start). The AI planning +
  deploy ladder consume ~2 min of the 5-min budget, leaving too little time for the pod to
  boot. The app's own generate step waits up to 900s — the 5-min cap is a TEST requirement,
  not the app's.
- **A DEAD civitai URL** (`https://civitai.com/api/download/models/101800`, TeeKaysTittyTime
  LoRA → HTTP 404 "Resource not found") is queued by the AI and the bootstrap's
  download-wait loop treats ANY failed download as FATAL (`exit 1`). FIXES TO APPLY:
  (1) the bootstrap should SKIP a failed download with a warning instead of aborting (the
  generate step's pre-submission model check + the AI self-correct loop handle a missing
  model); (2) blacklist/replace the dead URL so the AI stops proposing it.
- **The plan-card button bug was fixed** in `frontend/app.js`: `btns.hidden = true` alone
  was overridden by CSS; now also `btns.style.display = "none"`.
- **The frontend's model-size display can be wrong** (it showed "17.20 GB / 18.81 GB" for
  Krea2-realism-V2 while the pod log shows the real file is 1.4 GiB) — the size metadata in
  the recipe library is stale; the download itself is fast.

### 19.5 App-close ABORTS the harness (user mandate — PERMANENT REQUIREMENT)

- **If the user closes the app during a harness run, the harness MUST abort immediately** —
  fail the current check with evidence and STOP running further checks. It must NEVER keep
  waiting out its timeouts for minutes after the app is gone.
- **THE ABORT EVIDENCE MUST BE UNAMBIGUOUS (user mandate — "make it clear that I manually
  closed it, no confusion"):** the report must say "THE USER CLOSED THE APP WINDOW (detected
  at HH:MM:SS, signal: ...)" — never a vague "the app was closed". Implemented in
  `scripts/test/harness.py`: `_mark_app_closed()` records the detection timestamp + which
  signal fired (CDP port closed / log stall / process exit) and prints a loud
  `[harness] APP WINDOW CLOSED at HH:MM:SS` line; `_app_closed_evidence()` builds the report
  evidence from those.
- **Assume the app closing means something went wrong and INVESTIGATE, then CONTINUE (user
  mandate):** when the user closes the window mid-run, (1) read `dist/dashboard.log` + the
  pod-side logs for what went wrong BEFORE the close (crash, upstream error, failed
  generation), (2) fix any real bug found (rebuild the exe if bundled files changed), and
  (3) CONTINUE the task (e.g. keep running the harness until the streak goal) — a user close
  is a signal to investigate, not a reason to stop working. The app's own exit failsafe
  fires pod termination on close, so aborting costs nothing.
- **PERMANENT REQUIREMENT:** EVERY harness case, present and future, MUST abort within ~1 s
  of the app window closing. This is a property of the HARNESS CORE (`_run_check_with_app_watch`
  in `scripts/test/harness.py`), not of any individual case, so every new case inherits it
  automatically — NEVER implement app-close detection inside a case, and never bypass the
  core wrapper. For the two-signal detection mechanism (CDP port probe + 20 s log-stall
  fallback), see the HARNESS APP-CLOSE post-mortem in `LESSONS.md`. If a future run ever
  again keeps waiting after the app is closed, suspect a case that bypasses
  `_run_check_with_app_watch` — do NOT re-diagnose from scratch.

### 19.6 NO TIER-0 PROMPT SIZE CAP (user mandate 2026-09-26)

- The assistant's Tier 0 (always-sent) system prompt has **NO size cap**. The retired
  `context_fetch_chat` case asserted `< 12,000` chars, which FALSE-POSITIVED on
  legitimately-larger instructions. Do NOT add ANY size/token assertion on the Tier 0
  prompt to a harness case, and do NOT condense instructions just to satisfy a size number.
- The `context_fetch_chat` case was RETIRED (user mandate) after its BEHAVIOR checks passed
  (on-demand fetches + receipt line + a normal answer); its file is deleted — do NOT re-add it.

### 19.7 THE HARNESS JUDGES THE SCREEN, NOT ONLY THE FEATURE (user mandate)

**Every harness run is a FULL product review, not a functional smoke test.** A green check
that ships a clipped field, an overflowing table, a truncated label the user cannot recover,
or a control buried under another panel is a FAILED check. Functionality is necessary,
never sufficient.

1. **Every new feature's case captures a screenshot of EVERY user-visible state** (default,
   populated, empty, overlay, scrolled), not just one. A case that asserts DOM state without
   a screenshot of each state is incomplete.
2. **The AI MUST OPEN AND LOOK AT EVERY SCREENSHOT IT CAPTURES** — the real image, never
   infer from source or from a passing check — and report what it actually sees. "The check
   passed" is not a visual verdict.
3. **Judge every screen on five axes:** (a) FUNCTION — does it work; (b) INTUITIVE — can a
   non-coder find and understand it with no explanation; (c) READABLE — text fits, nothing
   clipped or overflowing, adequate size; (d) UNDERSTANDABLE — labels, units and empty
   states say what the user needs; (e) AESTHETIC/ORGANIZED — alignment, spacing, grouping,
   no cramped or dead panels.
4. **A defect on any axis is a defect like any bug** — report it with the screenshot and fix
   it (after the harness-findings approval gate in §23). The final response states what the
   screenshots showed, including the ugly parts. Never describe a screen you did not open.

## 20. Mods_to_make.md — the user's personal modification list (user mandate)

- `Mods_to_make.md` in the project root is **USER-ONLY** — the AI is **READ-ONLY** on this
  file and must NEVER edit, reformat, or delete anything in it. Only the user writes to it.
- **THE MODS FILE IS NOT THE REPORTS FILE (user mandate 2026-11-24):** reports live in
  `dist/Reports_to_make.md` and are worked through §26 + `reference/rules/02-reports.md`.
  Never merge the two, never write a report into `Mods_to_make.md`, and never treat a
  report as a mods "Now:" item.
- The file tracks modifications the user wants now and later. Structure: a `Now:` section
  (implement when asked), a `To verify:` section (recently implemented mods awaiting log
  verification), and a `Later:` section (brainstorm/plan only — do NOT implement until the
  user moves an item to Now or explicitly asks).
- When the user says "implement the changes in Mods_to_make.md" (or similar), READ the file
  and implement the `Now:` items WITHOUT editing the file. Marking items done is the USER's job.
- Items in `Later:` may be discussed/brainstormed when asked, but never implemented on your own initiative.
- **THE `To verify:` SECTION IS VERIFICATION-ONLY — NEVER "Now" WORK (user mandate):** every
  item under `To verify:` is a mod that was ALREADY implemented and is awaiting log
  verification. The AI must NEVER treat a `To verify:` item as new work to implement, even
  when it reads like a fresh request. The AI's job there is ONLY to check the logs and
  confirm the mod landed (per §20.1 step 3). An item becomes implementable ONLY when the
  USER moves it into `Now:` (or explicitly asks for it).
- **LINE-NUMBER REFERENCES (user mandate):** whenever referring to a specific mod in the
  file, ALWAYS cite its line number (e.g. "the stall-history mod at Mods_to_make.md:5") so
  the user knows exactly which mod is meant. Re-read the file first to get the CURRENT line
  numbers; they shift whenever the user edits the file.
- **`git add -A` STAGES THE USER-ONLY FILE — UNSTAGE IT BEFORE COMMITTING (seen live):** the
  user often has uncommitted edits in `Mods_to_make.md`, so a blanket `git add -A` stages
  it. Because the AI is READ-ONLY on that file, run `git restore --staged Mods_to_make.md`
  before committing so the AI's commit contains ONLY the AI's own changes and never the
  user's in-progress mods list.

### 20.1 Reference-trigger protocol (user mandate)

ANY simple reference to the file — "Check Mods_to_make.md", "Mods to make", "the mods file",
or similar — triggers this EXACT sequence in that same conversation:

0. **BEFORE implementing anything, check each `Now:` mod for ALREADY-IMPLEMENTED status:** the
   user may have forgotten to move a completed mod out of `Now:`. For each mod: inspect the
   ACTUAL code (not memory, not a prior session's paragraph claims) to confirm the implementation exists, is
   sound and complete, AND that the exe was rebuilt and the work committed. If a mod is
   fully done → do NOT re-implement it; instead inform the user it is already implemented
   and prompt them to move it to the `To verify:` section. Only implement mods that are
   genuinely missing or incomplete.
1. **Implement the `Now:` section** (the remaining genuinely-missing mods) in that
   conversation (without editing the file).
2. **When implementation is complete**, notify the user EXACTLY which mods were implemented
   and PROMPT them to move those items to the `To verify:` section (the user moves them —
   the AI never edits the file).
3. **In the same conversation**, also check the `To verify:` section: read the logs
   (`dist/dashboard.log` + relevant data files) to confirm each mod LANDED and the app is
   behaving properly.
   - If a mod is verified working → PROMPT the user to delete it from the file.
   - If a mod is NOT working → FIX it and LEAVE it in `To verify`.
   - If there is INSUFFICIENT log evidence for a mod (it was never exercised) → do NOT
     prompt the user to delete it; say what test would produce the evidence.

### 20.2 Standardized analysis table (user mandate)

Whenever the AI presents its analysis of the items in `Mods_to_make.md` (the `Now:`,
`To verify:`, or `Later:` sections — any per-item status report), it MUST present the
per-item results as a MARKDOWN TABLE with ONE ROW PER ITEM and these columns:

| Line | Recommended action | Analysis & rationale |
|---|---|---|

- **Line** — the item's CURRENT line number in `Mods_to_make.md` as a PLAIN NUMBER only
  (e.g. `9`) — NEVER a filename link or `Mods_to_make.md:N` spelling. Re-read the file
  first; line numbers shift when the user edits it.
- **Recommended action** — ONE short verdict per item: `delete` (verified working — prompt
  the user to remove it), `move to To verify` (a `Now:` item just implemented), `keep`
  (stays where it is), `fix` (not working — the AI will fix it), `needs test` (insufficient
  evidence — name the test that would produce it), or `brainstorm only` (a `Later:` item —
  never implement).
- **Analysis & rationale** — a concise per-item justification: what the evidence showed (log
  lines, data files, code locations) and WHY that action follows.

More detailed per-item information (evidence excerpts, test steps, explanations) MAY follow
outside the table, but the table itself is MANDATORY.

---

## 21. AI-behavior fixes: INSTRUCTION-ONLY FIRST (user mandate)

- For ANY issue involving the AI agent's BEHAVIOR (wrong plan shape, bad model picks, wasted
  or repeated fetches, refusals, loops, missing information), the AI MUST FIRST design a fix
  using ONLY the AI instructions — the Tier 0 prompt in `backend/assistant.py`, the fetcher
  catalog + request-type map in `backend/context_fetchers.py`, `backend/assistant_knowledge.md`,
  and `backend/assistant_guidelines.md`.
- ONLY if the issue CANNOT be sufficiently fixed with instructions alone may app-code
  changes be considered.
- RATIONALE: hardcoded app-side guards FALSE-POSITIVE on CORRECT AI behavior and block
  legitimate execution. The app must not try to detect "bad AI behavior" and intervene; the
  AI's own instructions are the enforcement.
- This does NOT forbid app changes that are pure DATA/plumbing fixes (a dead URL, a broken
  fetcher, a dedupe mechanism) — it forbids NEW behavioral guards/safety nets that
  second-guess the AI.
- When an app change IS needed, prefer a REMOVAL of a false-positive guard over adding a
  smarter guard.
- **SCOPE:** this file governs the AI CODER's behavior. The built-in AI AGENT's behavior is
  governed by the app's OWN instructions — the Tier 0 prompt in `backend/assistant.py`, the
  fetcher catalog + request-type map in `backend/context_fetchers.py`,
  `backend/assistant_knowledge.md`, and `backend/assistant_guidelines.md`. Put AGENT-behavior
  rules THERE, never here.

---

## 22. Harness verification runs in a FRESH SUBTASK (user mandate)

- **After ANY task that modifies the app, END the task by SUGGESTING a harness run and
  ASKING the user whether to run it.** Never run the harness on your own initiative (see
  §8a). The suggestion must name the exact case(s) and whether they spend money.
- **If the user accepts, run the harness in a NEW SUBTASK (a fresh context window)** — NOT in
  the current conversation. RATIONALE: the harness produces large output and the current
  conversation is already large; a fresh subtask keeps the parent cheap and gives the fixer
  the harness output in context.
- **The parent MUST hand the subtask a COMPLETE brief:** the user's original request; the
  brainstorming/design intent; exactly what was changed (files + a summary); the exact test
  command(s); the ideal behavior (what PASS looks like); and the rules (money authorization,
  instruction-first fixes per §21, rebuild the exe if bundled files change, report findings
  and do NOT commit until the user approves per §23, no questions, concise report).
- **The subtask runs the harness, DIAGNOSES and REPORTS every issue with a proposed fix,
  and does NOT fix until the user approves** (the approval gate in §23); the parent presents
  the findings and waits. Fixes are INSTRUCTION-FIRST (§21).
- **TARGET THE SPECIFIC ISSUE FOUND — even when it is NOT what the case was originally
  testing (user mandate).** A harness run often exposes a defect unrelated to the case's
  stated purpose. The re-run MUST confirm BOTH (a) the original case still works AND (b) the
  specific issue found — plus anything else wrong in that run — is resolved. Keep iterating
  across ALL cases until every issue that arises in every harness run is resolved, not just
  the issue the case was designed for.
- **The subtask returns a CONCISE report** (NOT raw logs): what it tested, per-check
  results, what it fixed, what remains unresolved, and any considerations for the parent.
- **The parent re-evaluates the report**, makes any adjustments, and — if needed — spawns
  ANOTHER fresh harness subtask. The two tasks must communicate tightly.
- **NEVER condense the AI instructions to satisfy a test** (§19.6). If a test asserts a
  size, the test is wrong.
- **A subtask CANNOT ask the user questions** — the brief must be complete enough that it
  does not need to.

---

## 23. THE HARNESS-FINDINGS APPROVAL GATE (user mandate)

When a harness run happens, the AI MUST treat the run as a REPORT, not as permission to
start fixing:

1. **RUN** the harness (in a fresh subtask per §22; the relevant cases only).
2. **REPORT** every finding in plain English, grouped per case: what failed, the exact
   evidence (the failing check + its line), and the PROPOSED fix (which file, what behaviour
   changes). Include screenshots the AI actually opened and what they show.
3. **STOP AND WAIT for the user's explicit approval of each proposed fix BEFORE editing any
   app code, rebuilding, or committing.** A stale test assumption counts as a finding too:
   propose the TEST fix and wait. (Because a subtask cannot ask the user, the parent
   presents the findings and waits.)
4. **ONLY AFTER APPROVAL:** implement, rebuild once, re-run the harness to prove the fix,
   then commit.
5. **NO FIX, NO REBUILD, NO COMMIT between the report and the approval** — the report IS the
   gate. (The one exception is a fix the user explicitly asked for in the same message,
   e.g. "fix the startup screens"; that part is pre-approved, everything else still waits.)

In addition, a harness subtask NEVER stops at "it passed": for EVERY run it reads the ENTIRE
log section for that run (see FULL-LOG REVIEW in the preamble) and DIAGNOSES every anomaly —
a FAILED check, a WARNING, an ERROR, a `[Assistant] CONFUSION:` line, a malformed/ignored AI
block, a fetch loop, a duplicated/duplicate fetch block, or any behavior that is not the
IDEAL behavior. A PASS score alone does NOT end the task. Fixes are INSTRUCTION-FIRST per
§21 (edit the AI-facing instructions: the Tier 0 prompt in `backend/assistant.py`, the
fetcher catalog / request-type map in `backend/context_fetchers.py`,
`backend/assistant_knowledge.md`, `backend/assistant_guidelines.md`). App-code changes are a
last resort and only for pure DATA/plumbing fixes (a dedupe mechanism, a broken fetcher, a
dead URL) — never a new behavioral guard that second-guesses the AI.

---

## 24. (removed)

The app time-lock editing-window rule was removed 2026-11-02 (user request): the AI may
edit, build, and push at any hour. There is no editing window. The app's own time-lock code
is unchanged and currently 24-hour (`backend/time_lock.py` has `WINDOW_START_HOUR = 0`,
`WINDOW_END_HOUR = 24`); restoring the old 6pm–9pm app lock means setting those constants
back to `18` and `21` — nothing else. If the removed AI-editing rule is ever wanted back,
recover it from git history (commit `99e427e` added it).

---

## 25. Cheapest-model trigger, cost tracking and retrospective close-out (user mandate)

**END OF EVERY CONVERSATION — MANDATORY CLOSE-OUT:** at the end of every conversation, run
the one-command close-out (§25.4) with the user's real usage block — the token counts:
steps, input, cache-read, cache-write, output, reasoning, hit rate, and dollars. Write the
ledger entry, the dated lessons entry, the index line and the TOP TRAPS lines, append any
new rule, and run the retrospective analysis (§25.5) ending with the MEASURE line. NEVER
invent, estimate or round a number; if the user has not pasted a usage block, ASK for the
tokens and the price before writing anything. This close-out is mandatory even when the task
looks trivial.

The user copied the Medical School Tutor BEHAVIORS over in spirit, not in wording. They must
happen here, in Kilo's own tools and in this app's own files. Nothing in this section points
at an MST file.

### 25.1 CHEAPEST-MODEL TRIGGER — runs ONLY when the user asks (exact)

Trigger phrases: "cheapest model", "find the cheapest model", "what's the cheapest
endpoint", or a clear variant. When the user does NOT say one of those, skip this whole
block: no price check, no config write, no model name, no stop-and-wait. Do the requested
work and give the confirmation sentence in §25.2.

When the user DOES ask, do exactly this and nothing else until step 5:

1. Run `bash` → `powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1`
   from the project root. It prices every listed model against the REAL per-conversation
   averages in `scripts/token-usage.jsonl`.
2. Run `bash` → `node scripts/model-probe.js` for the live endpoint prices and capability flags.
3. Report the winner under BOTH bases — the RATE basis (price per 1M tokens) and the
   MEASURED basis (real dollars per conversation from the ledger). Recommend the model that
   wins both; when they split, say which wins which and why. For the full routing procedure,
   `read` `reference/rules/01-model-routing.md` §3 at that point — it is NOT injected, so
   open it on demand.
4. If the winner changed, write the winning model + provider into BOTH `.kilo/kilo.jsonc`
   and `kilo.json` at the project root. Keep those two files byte-identical — the VS Code
   extension reads `kilo.json`.
5. In the first visible response state the model, the endpoint slug, the $/1M input and
   output prices, and this sentence exactly: "pick it in the model picker (Ctrl+P → Models,
   or /models) to use it now."

**THE MODEL PICKER IS USER-INTERACTIVE.** You wrote the config; the user picks the model in
the interface. Never claim you switched the model.

### 25.2 COST & QUALITY CONFIRMATION — one sentence, every conversation

The start-of-conversation cost & quality confirmation (the three priorities, the opening
sentence with its read-before-touch clause and its close-with-retrospective clause, and the
on-request model-check rules) lives in **§0 — THE CONVERSATION COST & QUALITY MANDATE** at
the top of this file. That confirmation is stated in EVERY conversation, ALWAYS — it is
never skipped and never replaced. This §25 block carries the cost tracking + close-out
machinery; §0 carries the opening behavior. Cost is always second to quality.

### 25.3 END-OF-TASK LEDGER ENTRY — where the numbers come from

The AI cannot see the real token meter. The ONLY valid source is the usage block the user
pastes, which looks like:
`128 steps · $0.44617 · In 4,328,286 · Out 39,528 · Reason 169,866 · Cache R 44,329,994 · W 0 · Hit Rate 91.1%`
Read it as: steps = 128, dollars = 0.44617, input = 4328286, output = 39528, reasoning =
169866, cache-read = 44329994, cache-write = 0. NEVER invent, estimate or round these
numbers — a guessed number poisons every later "cheapest model" answer. If the user has not
pasted a block, ASK for the tokens and the price before writing anything. A task with no
usage block gets NO ledger entry and the close-out says so.

**TWO SEPARATE SETS OF RECORDS — NEVER MIX THE PROJECTS.** This project's cost ledger is
`scripts/token-usage.jsonl` with backups in `scripts/ledger-backups/`; both are gitignored
and machine-local. This project's dated lessons, TOP TRAPS and KNOWN PROJECT FACTS live in
`LESSONS.md`. NEVER read from or write to the MST project's ledger or its
`.roo/rules/01-mst-behavior-lessons.md` — those records describe a different app and would
corrupt both sets of averages.

**WRITE THE LEDGER ENTRY WITH THE TRACKER** (one entry per task):

```
node scripts/token-tracker.js --add --in N --cache N --out N --reasoning N --cachewrite N --steps N --cost D --model "DeepSeek V4.1 Flash" --modelid deepseek/deepseek-v4.1-flash --provider <endpoint slug> --task "<short task label>" --outcome <success|pending-verification|verified> --note "<one line: what shipped>"
```

The tracker reads the model from `.kilo/kilo.jsonc` when `--model` is omitted and backs the
ledger up before every write. Reasoning is billed at the completion rate — always pass it.
Get the endpoint slug from the provider column of the price check or the `--report` output;
combine provider + quantization (`streamlake/fp8`, not `streamlake`).

- **NEVER CLEAR THE LEDGER** unless the user explicitly says so ("clear the token tracking",
  "start the ledger fresh"). `--clear` refuses without `--confirm` for this reason. Size is
  never a reason to wipe it.
- **READ IT BACK WHEN THE USER ASKS ABOUT COST.** `node scripts/token-tracker.js --report`
  prints the per-model averages (tokens, steps, dollars per conversation). Answer "what's
  cheapest" from those REAL numbers plus the live endpoint prices from
  `node scripts/model-probe.js` — never from a guess. Compare like-for-like with `--by-task`,
  because a model used for only one kind of work has an average that reflects the tasks, not
  the model.

### 25.4 THE ONE-COMMAND CLOSE-OUT — do not spread it across turns

Run the close-out ONCE at the END OF EVERY CONVERSATION, as ONE `bash` call, from the
project root:

```
node scripts/finish-retrospective.js --in N --cache N --out N --reasoning N --cachewrite N --steps N --cost D --model "…" --modelid … --provider … --task "…" --outcome … --title "THE ROUND NAME" --summary "one or two lines" --traps "TRAP ONE|TRAP TWO" --rules "the new rule text" --files "path/one.js path/two.js" --commit "<imperative message>"
```

It writes the ledger entry, the dated lessons entry, the index line and the TOP TRAPS lines
into `LESSONS.md`, appends any new rule to §12.1 of this file, then commits and pushes. Every
flag is optional — run only the parts you need. `--dry` prints the plan and writes nothing;
`--selftest` proves the anchors against temp copies without touching the ledger or git. WHY
ONE CALL: cost is steps times context size — a close-out spread over ~8 turns costs about
$0.05 in an 80-step conversation. Keep the chat receipt under about 150 words; the detail
belongs in the lessons file.

**THE ALWAYS-LOADED CONTEXT GUARD (2026-11-08, MST port) runs FIRST in this close-out:** the
always-loaded set (`AGENTS.md` + `.kilo/rules/00-kilo-tool-map.md`) is re-sent on every step of
every conversation, so it must not silently regrow. `scripts/_verify_rules_size.js` enforces a
byte budget on it, verifies no dated history leaked back into `AGENTS.md` (it belongs in
`LESSONS.md`), and confirms the operating sentinels are intact. If the guard fails, the close-out
ABORTS (nothing written, nothing committed) so the AI is forced to trim before declaring done.
Run it standalone any time with `node scripts/_verify_rules_size.js`. The `instructions` array of
`kilo.json` / `.kilo/kilo.jsonc` stays EMPTY — `AGENTS.md` + the tool map are the auto-discovered
set, and nothing may be added to the array (a file added there double-loads).

### 25.5 RETROSPECTIVE AND LESSONS — §12 carries the MEASURE, LESSONS.md carries the history

- **THE RETROSPECTIVE IS §12 AND IT ENDS WITH THE MEASURE.** The §12 self-review must end
  with a MEASURE line carrying the same real numbers — steps, input, cache-read, cache-write,
  output, reasoning, hit rate, dollars — plus one sentence on what went well and one on what
  to change. It is the same usage block as the ledger entry; write it once and use it twice.
- **DATED LESSONS, TOP TRAPS AND KNOWN PROJECT FACTS LIVE IN `LESSONS.md`** — read its TOP
  TRAPS / KNOWN PROJECT FACTS sections before touching a feature that has a recorded fact or
  trap, and append through the close-out script. LESSONS.md is NOT auto-injected (not every
  task needs it); open it on demand, exactly like `reference/rules/01-model-routing.md`.
- **IF SOMETHING WENT WRONG, ADJUST THIS FILE IN THE SAME TASK (§12 item 3):** add a rule
  under §12.1, tighten an existing rule, or record a new known fact / post-mortem in
  `LESSONS.md`.

- **RULES-ONLY CHANGES NEED NO REBUILD.** A change to this file, `AGENTS.md`, `kilo.json`,
  `.kilo/kilo.jsonc`, or `.gitignore` is not bundled into the exe. Only `frontend/`,
  `backend/assistant_knowledge.md`, `backend/assistant_guidelines.md`,
  `backend/open_questions.json`, `backend/custom_node_registry.json`, and
  `backend/pod_status_helper.py` are bundled — those require the rebuild gate in §4.

---

## 26. The reports file (`dist/Reports_to_make.md`) - trigger pointer

The app has a Reports panel (the flag button in the icon rail). Submitting a
report writes the user's words into `dist/Reports_to_make.md` (the same ONE data
store as every other live file) with attached screenshots in `dist/reports/`.
It is USER DATA: never commit it, never overwrite it with a template, never
reformat it. It is a DIFFERENT file from `Mods_to_make.md` (§20) and the two are
never merged.

**READ `reference/rules/02-reports.md` BEFORE acting on any of these phrases:**
"check my reports", "the reports", "open reports", "pending verification",
"tracking reports", "Reports_to_make", or a report's title / time / content.
That file is the whole procedure (format, status tiers, the allowed writes, the
open-reports round, the evidence-only verification pass, image reports,
tracking, and the scope boundary).

The load-bearing points, so a partial memory never drives a wrong action:
1. The `Status:` line is the ONLY line the AI changes: `OPEN` -> `PENDING
   VERIFICATION` after implementing (never straight to `FIXED`). A block with
   `Track After Fix: yes` goes to `TRACKING` instead, with the addendum inside
   the same block. A `TRACKING` block is never re-statused - it gets a verdict.
2. The verification pass is EVIDENCE-ONLY: no code edits, no rebuild. `FIXED`
   needs hard proof in `dist/dashboard.log` (source runs: root `dashboard.log`)
   plus the on-disk data; no evidence leaves the report `PENDING`.
3. A report with `Screenshot:` lines carries image evidence - `read` EVERY named
   file (images render). If this model cannot read images, do not touch that
   report at all and say so.
4. Reports filed after the conversation started are out of scope; so is any
   report missing from the first read and the approved plan.
5. All normal rules still apply: the §7a plan gate, §6a read-before-touch, the
   §4 rebuild gate (unless the user says not to rebuild, e.g. a pod is up), and
   committing only your own files (never `git add -A`, never `dist/`).
6. A new feature's close offers tracking as a TRACKING report, inside ONE close
   block with the harness offer (§8a/§22) and the token/price ask (§25).

---

## 27. Experiment analysis - answer EVERY question, every time (user mandate 2026-11-28)

When the user asks to analyze an experiment (any phrasing: "check the experiment",
"analyze the experiment", "did it track the results", "did it record properly", etc.),
the reply MUST explicitly answer ALL of the following, in plain English, with evidence
(the log line, the `file:line`, the on-disk data), and never only some:

1. Did everything run smoothly AND did the experiment run properly? (ONE question: every
   job carried its intended stack, seed and settings - or did any job fall back to
   defaults and invalidate its cell?)
2. Was the experimental design good?
3. Did the AI analyze the results well?
4. Did it track the results properly and thoroughly?
5. Will the tracked results make the future agent design prompts and images that align
   with the experiment?

PLUS, always: was the general intent of experiments achieved - a VALID, recorded,
actionable finding that will improve future generations (not merely images produced)?
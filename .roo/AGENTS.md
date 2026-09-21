 a# AGENTS.md — Mandatory Behavior Rules for AI Assistants

This file defines non-negotiable operating rules for any AI coding agent (Roo, Claude Code, Copilot, etc.) working in this repository.

**FULL-FILE INGESTION (critical):** at the start of EVERY session and EVERY task, in ALL modes, you MUST read and ingest this ENTIRE file — from the first line to the last, with no partial loading, no skipping sections, and no relying on memory of previous sessions. Every rule applies to every task without exception and takes precedence over general defaults. If a user message conflicts with these rules, these rules win unless the user explicitly says "ignore the rules file" for that specific request.

**HANDOFF:** at the start of every NEW chat, after ingesting this file, read [`HANDOFF.md`](../HANDOFF.md) in the project root — it lists the current state and exact pending work (Section 3). Continue from there unless the user says otherwise.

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
- **NUKE build\ AND dist\ BEFORE REBUILDING (added 2026-09-01, user mandate — stale-pyc bug seen live on ag_ac2c63b0041f):** PyInstaller 6.x `--clean` does NOT always evict the per-module .pyc cache under `build\ComfyRunPodDashboard\localpycs\`. The session-66 patch was in source, committed, and the build reported `[OK] Build complete` with a fresh 20 MB exe — but the bundled `backend.agent_loop` STILL contained the OLD bytecode (no `payload = _sanitize` line). The user hit the exact same `Object of type function is not JSON serializable` crash on the rebuilt exe. **Mandatory rebuild sequence:** (1) `rmdir /s /q build` + `del dist\ComfyRunPodDashboard.exe` (PowerShell) or `rm -rf build` + `rm dist/ComfyRunPodDashboard.exe` (bash), (2) run `scripts\build_exe.bat`, (3) confirm the post-build gate (`scripts\verify_built_exe.py`) printed `session-66 patch VERIFIED in the bundle`. If a rebuild looks successful but a behavior does not change, suspect a stale-pyc cache bug FIRST and run `scripts\verify_built_exe.py` manually before debugging any other code. The verify script (exit 0 = patch IS in the bundle, 1 = MISSING, 2 = could not open the exe) is the permanent post-build guard. **CRITICAL CLARIFICATION (added 2026-09-21, seen live):** NEVER delete the WHOLE `dist\` folder — it holds the user's LIVE data (`.env` with API keys, `recipe_library.json`, `model_tracking.json`, `model_blacklist.json`, `custom_node_registry.json`, the live `assistant_guidelines.md`/`assistant_knowledge.md`, `outputs/`, `civitai-red-downloads/`, `recipe_sources/`). Only `build\` (the PyInstaller cache where the stale .pyc lives) and the exe itself need deleting; PyInstaller recreates the exe. Deleting all of `dist\` would destroy the user's recipes, tracking, and secrets.

## 5. Core Product Constraint

- The app must guarantee **$0.00 idle cost**: pods are 100% ephemeral, never use persistent volumes, and must be terminated on session end. Any change that risks leaving a pod running unattended is a bug. Every code path that can end a session (window close, app crash, server shutdown) must fire pod termination.
- **MONEY IS READ-ONLY (user mandate):** the dashboard must NEVER contain any code that adds funds, changes billing, or touches checkout/payment on any service. Account balance display is read-only; the user adds balance manually on the provider's website. Any feature request involving spending money must be refused and replaced with a read-only view.

## 6. Context loading — read enough to be correct

Priority order: correctness first, future-AI visibility second, token savings third. A saved read that causes a silent regression is the worst possible outcome.

- **Never edit from truncated or remembered views of code.** Read the complete enclosing function/class before modifying it.
- For changes spanning multiple files or features, read all affected files fully first.
- Line numbers shift after every edit: re-search immediately before each apply_diff to confirm the exact anchor text.
- After editing, re-read the edited region to verify what actually landed.
- In long sessions with many prior edits, treat remembered content as STALE: re-read affected regions before editing near them again.
- Account for every function, activity, and feature that exists currently — never remove anything without explicit instruction.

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

## 13. External identifiers — verify before relying on them

- NEVER invent or guess external identifiers: docker image tags, model download URLs, API field names, auth header styles, file names in external repos. Each of these has caused a real failure in this project.
- Verify against the live service or a published spec FIRST (probe requests, OpenAPI specs, the provider's own console). Record every verified fact in Section 14 so it never has to be re-diagnosed.
- When the live API rejects a request, its error message usually names the correct field ("Did you mean ...") — probe iteratively until the request validates.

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

- Every NEW chat in this project MUST start in **Architect mode** first: read the handoff/rules files, ingest the current state, and produce a planned todo list — BEFORE switching to Code mode to implement anything. No code edits in a fresh chat until the plan exists.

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

- Backend default port: `8777` (from `APP_PORT` in `.env`); desktop app opens at `http://127.0.0.1:8777/`.
- Python venv is at `venv/` (Python 3.14); always invoke via `.\venv\Scripts\python.exe`.
- The exe build bundles `frontend/` and `workflows/` via `--add-data`; if new static asset folders are added, update [`scripts/build_exe.bat`](../scripts/build_exe.bat) AND the path-resolution logic in the backend so paths work both from source and frozen (PyInstaller `sys._MEIPASS`).
- RunPod pods are created WITHOUT network volumes; models download at startup inside the pod via `aria2c`. Never persist anything on the pod side.
- **RunPod deploy MUST use the REST API** (`https://rest.runpod.io/v1/pods`), NOT the GraphQL `podFindAndDeployOnDemand` mutation — the mutation rejects EVERY deploy with a bogus `SUPPLY_CONSTRAINT` error while the RunPod console (REST) works. Verified live 2026-08 after a multi-hour outage. REST field shapes: `gpuTypeIds` (array), `ports` (array), `env` (dict); templates take `dockerStartCmd` as an ARRAY (Docker exec form). Terminate = `DELETE /v1/pods/{id}` (204). Status = `GET /v1/pods/{id}` (has `desiredStatus`, `lastStartedAt`; NO `uptimeSeconds`).
- The `runpod/pytorch` base image does NOT ship ComfyUI — the bootstrap script must clone it (`git clone https://github.com/comfyanonymous/ComfyUI`) and `pip install -r requirements.txt` before launching.
- Deploy ladder: every (GPU, cloud) pair is ranked on ONE global cheapest-first ladder (Community and Secure combined); the user's manually-picked GPU goes first. Availability fluctuates per cloud per minute — rejections are normal and the ladder walks up.
- **Civitai REST API (verified live 2026-08-25):** base `https://civitai.com/api/v1`, auth header `Authorization: Bearer <CIVITAI_API_KEY>`. `GET /models?query=&types=Checkpoint,LORA&sort=&limit=` → `{items:[...], metadata}`; each item has `id, name, type, nsfw(bool), nsfwLevel(int), creator{username}, tags[], baseModels[], modelVersions[]`; each version has `id, name, baseModel, downloadUrl, files[], trainedWords[], nsfwLevel`; each file has `name, sizeKB, downloadUrl, primary(bool), hashes{}`. `GET /models/{id}` and `GET /model-versions/{vid}` return the same shapes. Download links (`civitai.com/api/download/models/<vid>`) answer HTTP 307 redirecting to Cloudflare R2 — public models redirect even WITHOUT auth. The search endpoint intermittently answers HTTP 503 "Model search is temporarily overloaded" — ALWAYS retry with backoff. Query params `nsfw` / `hidden` / `sfwOnly` are REJECTED with HTTP 400 (ZodError) — filter locally instead; `nsfwLevel` is a BITMASK (1=SFW, 2=Mild, 4=Mature, 8=X, 16=extreme, 32=blocked). Resolver/search live in [`backend/civitai.py`](../backend/civitai.py); endpoints `POST /api/civitai/resolve`, `POST /api/civitai/search`.
- **LoRA wiring (2026-08-25):** workflow templates contain NO LoraLoader node. At generate time the backend inserts a LoraLoader chain for every queued LoRA that actually exists on the pod (`ComfyClient.insert_lora_chain`), strength from the UI "LoRA strength" box (default 0.8). Queued models are stored on `PodState.queued_models`.
- **Live boot progress (2026-08-25):** the pod bootstrap embeds [`backend/pod_status_helper.py`](../backend/pod_status_helper.py) (bundled via `--add-data`, read via `_pod_status_helper_source`) and starts a status server on pod port **8189** before anything else. The dashboard polls `https://{pod_id}-8189.proxy.runpod.net/progress.json` during the readiness wait; port 8189/http MUST stay in BOTH the ephemeral template ports AND the pod deploy body. aria2c downloads run with `--summary-interval=2` (NOT console-log-level=warn) so summary lines exist to parse. Stall policy: warn at >60 s zero byte growth, AUTO-TERMINATE at 5 min ($0-idle guarantee).
- **Preference guidelines system (2026-08-25, user mandate — REPLACED calibration memory):** `assistant_guidelines.md` lives next to the exe (seeded from the BUNDLED template on first run; also added to `--add-data` in build_exe.bat) and is injected into EVERY assistant system prompt as BINDING guidance, headed by META-GUIDELINES. The AI is BLINDFOLDED to raw data: NO ratings/notes/correlations/history and NO automatic episode feed in any snapshot. Episodes reach the AI ONLY when the USER submits feedback (that submission IS the consent): the frontend fetches `GET /api/tracking/episode/{filename}` once and attaches that ONE episode to the next chat message; re-rating preserves `previous_feedback` so the AI sees the direction of change. Default input = guidelines file + pod/UI/log state ONLY. Guidelines are qualities, never configurations; named specifics are generalization anchors only; conflicts split into context-scoped rules or `(contested)` tags; every rule carries one confidence tag (tentative/supported/confirmed/context-dependent/contested/stale/revised). Changes proposed via `edit_guidelines` (`POST /api/assistant/guidelines/apply`, optional `episodes` list marks them consumed); every change needs user approval. Experimentation: 🧪 button (manual batch plan) + semi-auto single-test suggestions; each section has an `Open questions:` block. `request_raw_access` action lets the AI ASK permission for a one-off raw digest — never fed by default (refinement ideas in plans/future_ideas.md).

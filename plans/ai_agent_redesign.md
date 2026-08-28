# AI Agent Redesign — Expert Agent Spec

Status: DRAFT for user review. No code changes until the user approves this spec.

## 1. Diagnosis — why the current AI underperforms

Evidence-based issues found by reading `backend/assistant.py`, `frontend/app.js`,
`assistant_knowledge.md`, and `assistant_guidelines.md`.

### 1.1 It is NOT an agent — it is a single-shot chat with a script template
- The "agent mode" is one hard-coded plan shape:
  `set_prompt → set_negative_prompt → add_model → launch_pod → generate`.
- It cannot loop, observe an intermediate result, branch, or self-correct.
  It proposes one linear plan and stops. There is no observe→decide→act→verify cycle.
- The user wants a real agent that ASSEMBLES an algorithm from building blocks
  to fit the goal. Today the algorithm is fixed, not assembled.

### 1.2 No real function-calling — fragile text-JSON parsing
- Actions travel as fenced `app-actions` / `app-plan` / `web-tool` JSON blocks
  inside free text. The code has `_repair_actions_json`, invalid-JSON retries,
  and empty-reply retries — all compensating for a fragile protocol.
- A real agent should use proper tool/function calling so the model emits
  structured, validated tool calls reliably.

### 1.3 The AI is starved of the actual generation logic
- The knowledge file describes the app at a high level but does NOT give the AI
  the algorithmic knowledge to run a generation: how a workflow graph is built,
  how nodes connect, how the sampler is injected, how base-model must match
  checkpoint, how LoRA chains are inserted, how VRAM/resolution interact, how
  to choose a workflow for a prompt.
- It cannot "assemble an algorithm" because it does not know the primitives.

### 1.4 It cannot see the images it is supposed to judge
- The AI only ever sees filenames + metadata. It never sees the actual PNG.
- For a quality-focused image app this is a huge blind spot: it cannot judge
  whether a result matches the goal, so it cannot self-verify.

### 1.5 It cannot inspect live state on demand
- It gets one pre-baked snapshot per turn. It cannot query the pod, read the
  full log, check which models are actually installed, or inspect a workflow's
  graph when it needs to. Diagnosis is limited to whatever the snapshot had.

### 1.6 Error handling is shallow
- Auto-recovery just dumps the error and asks for a plan. There is no
  diagnostic toolkit (check pod → check models → check nodes → check workflow)
  to root-cause systematically.

### 1.7 Research is capped and shallow
- Web-tool is capped at 3 lookups per turn and is one-shot. It cannot do
  multi-step research (search → read → search → verify) to reach high
  confidence before acting. The user explicitly wants high-confidence research.

### 1.8 The guidelines (taste memory) are empty placeholders
- Every section is "(none learned yet)". The AI has essentially no learned
  taste, so personalization is theoretical.

### 1.9 No working memory across turns
- Beyond the guidelines file (updated only via user-approved edits), the AI
  has no memory of what it did, what worked, or the user's current project.

### 1.10 Approval friction contradicts "minimal input"
- Every step/plan needs approval. The user wants the AI to bear the load and
  only pause at genuine decisions.

### 1.11 Context bloat
- Knowledge (844 lines) + guidelines (331) + full snapshot + 50 log lines +
  12 turns of history is rebuilt every turn. Expensive and dilutes focus.

---

## 2. The finalized AI design

### 2.1 Core principle
The AI is a **goal-driven agent**. It:
1. Understands the goal (asks only when genuinely ambiguous).
2. Gathers live context on demand (not a static snapshot).
3. Researches gaps with multi-step, verify-before-act web lookups.
4. Assembles an **algorithm** — an ordered sequence of building-block actions —
   to reach the goal.
5. Proposes the algorithm once; the user approves it (minimal input).
6. Executes, observing each step, self-correcting on failure.
7. Verifies the goal was achieved.
8. Learns from feedback.

### 2.2 The expert knowledge the AI is given (new "generation logic" manual)

The AI is taught the full generation algorithm so it can assemble plans:

**A. The generation pipeline (end-to-end):**
- Pod lifecycle: template → create → bootstrap (clone ComfyUI, install nodes,
  download models) → ComfyUI online → ready.
- Workflow = API-format graph of nodes (class_type + inputs + outputs).
- Core node types: CheckpointLoaderSimple, UNETLoader, CLIPLoader,
  CLIPTextEncode, EmptyLatentImage, KSampler, VAEDecode, SaveImage,
  LoraLoader, ControlNetLoader, etc.
- Parameter injection: the app traces the sampler's positive/negative links to
  the CLIPTextEncode nodes and fills prompt, negative, seed, steps, CFG,
  sampler, scheduler; LoRA trigger words are appended to the positive prompt.
- LoRA wiring: a LoraLoader chain is inserted after the checkpoint for every
  queued LoRA, at the UI's strength (default 0.8).
- Checkpoint resolution: if a checkpoint was queued at launch, use that
  filename immediately; else scan `/object_info`.
- Output: saved to `outputs/YYYY-MM-DD/HHMMSS_<name>.png`, no subfolders.

**B. The decision algorithm (what the AI assembles):**
1. Understand the goal → subject, style, mood, framing, aspect, quantity.
2. Design the prompt (subject + style + lighting + composition + quality tags)
   and a matching negative prompt (quality baseline).
3. Choose the workflow/recipe whose base model matches the goal.
4. Choose the checkpoint from the recipe library (must match the workflow's
   base model: SDXL vs SD1.5 vs UNet-based like Krea-2).
5. Choose LoRAs from the library + strength.
6. Choose settings: steps, CFG, sampler, scheduler, resolution — must match
   the base model (SDXL: dpmpp_2m/karras, 25-30 steps, CFG 6.5-7.5, 1024²;
   SD1.5: dpmpp_2m_sde/karras, 30-40 steps, CFG 7-8).
7. Choose GPU: cheapest with VRAM ≥ concurrent-load + 2 GB (LoRAs/upscalers
   excluded from the floor).
8. Launch pod → generate → wait → verify output → collect feedback.

**C. Failure-resolution logic (the diagnostic algorithm):**
- Generation error → classify:
  - "missing node 'X'" → node_pack lookup → add_custom_node → relaunch.
  - "not in []" / model missing → model not installed / wrong type → fix.
  - out of memory → smaller resolution or bigger GPU.
  - timeout / 502 → pod not ready → check pod state → wait or relaunch.
- Pod boot failure → read log → classify (download failed, node install stuck,
  ComfyUI didn't start) → fix.

### 2.3 The REACTIVE AGENT — event listeners (user idea, adopted)

The AI is not just reactive (answers when asked) — it is PROACTIVE. It can
register EVENT LISTENERS: conditions on live app state that, when they fire,
automatically trigger the agent to act. This is the core upgrade from "chat"
to "agent."

**How it works:**
- The AI proposes a new action: `add_listener` with a CONDITION (a structured
  predicate over app state) and a RESPONSE (a stored plan or instruction the
  agent runs when the condition fires).
- The backend keeps a listener registry. A background task evaluates each
  listener against live state (and existing websocket events) on every state
  change.
- When a condition fires, the backend wakes the agent with the listener's
  stored response, the current state, and the event that triggered it. The
  agent then assembles/executes the appropriate algorithm.
- The user approves each listener once (it is a visible, removable card) and
  can delete it at any time. Billing actions inside a listener still require
  approval.

**Example listeners the AI can propose:**
- "When the pod becomes ready, generate the queued image."
- "When a generation fails, diagnose and propose a fix."
- "When a model finishes downloading, start the next one."
- "When the pod is idle for 30 minutes, warn me (or terminate)."
- "When a new output appears, collect feedback on it."
- "When the GPU I want becomes available, launch the pod."

This makes the AI able to "bear the load of info and state processing" — the
user states a goal once, and the AI watches and drives the app to completion.

### 2.4 The building-block toolset (proper function calling)

**Context tools (read-only, always available):**
- `get_app_state()` — full current state (pod, GPU, models, workflow, prompt).
- `get_pod_detail()` — deep pod status + boot stage.
- `get_pod_log()` — full pod log.
- `get_workflow(id)` — a workflow's graph.
- `get_recipe(id)` — a recipe's full detail.
- `get_output_metadata(filename)` — an image's embedded recipe.
- `list_outputs()` — recent outputs.

**Research tools (read-only, multi-step, high-confidence):**
- `web_search(query)` — returns ranked results.
- `fetch_url(url)` — reads a page.
- `node_pack(node_name)` — authoritative ComfyUI registry lookup.
- Research is allowed to loop until confidence is high, then the AI must
  state its confidence before proposing.

**Action tools (propose → user approves):**
- Form: `set_prompt`, `set_negative_prompt`, `set_seed`, `set_steps`,
  `set_cfg`, `set_sampler`, `set_scheduler`, `set_resolution`,
  `set_lora_trigger`, `set_lora_strength`.
- Models: `add_model`, `clear_models`, `use_recipe`, `add_custom_node`.
- Pod: `launch_pod`, `terminate_pod`.
- Generation: `generate`.
- Workflow: `edit_workflow`, `save_workflow`.
- Memory: `edit_knowledge`, `edit_guidelines`, `record_feedback`,
  `collect_feedback`.
- **Reactive:** `add_listener` (condition + response plan), `remove_listener`.
- **Expanded app control (user request):** the AI can drive essentially the
  whole app — import a recipe, edit a recipe, manage the custom-node registry,
  rebuild the baked image, change the disk size, set the workflow, manage the
  gallery, and configure app settings — not just the generation form.

### 2.5 The agent loop
1. **Understand** — ask a clarifying question only if the goal is ambiguous.
2. **Context** — call state tools to see the current situation.
3. **Research** — fill knowledge gaps with web lookups until confident.
4. **Assemble** — build the algorithm (ordered action sequence).
5. **Propose** — show the algorithm once; user approves (minimal input).
6. **Execute** — run each step, observing results.
7. **Self-correct** — on failure, diagnose → research → revise → retry.
8. **Verify** — confirm the output exists and matches the goal.
9. **Learn** — collect feedback and update guidelines.
10. **React** — register listeners so the AI watches state and acts
    autonomously on approved conditions.

### 2.6 Approval model (minimal input)
- The user approves the whole algorithm once (including the billing step,
  which is always visible).
- The AI pauses only at genuine decisions (e.g., a model pick, or a
  money-spending confirmation).
- The AI carries all state/info processing so the user only supplies the goal.
- Listeners are approved once and then run autonomously; billing actions
  inside a listener still require approval.

### 2.6a GUARDED ACTIONS — always require explicit approval (user mandate)
Full app control must never break anything or waste money. The following
actions ALWAYS require explicit user approval, even inside an already-approved
algorithm or a listener. Read-only actions (state queries, form pre-fill,
research) never require approval.

**Money / irreversible:**
- `launch_pod` (starts billing)
- `terminate_pod` (kills a running pod)
- `generate` (spends GPU time)
- `rebuild_image` (spends build time)

**Data-loss / destructive:**
- `delete_recipe`
- `clear_models`
- `edit_workflow` (modifies a saved workflow)
- `edit_knowledge` / `edit_guidelines` (modify the AI's memory)
- `update_preferences`

**Sensitive / installs code / changes cost:**
- `add_custom_node` (installs third-party code on the pod)
- `add_model` (queues a download URL — URL must verify first)
- `request_raw_access` (already gated)
- `import_recipe` (adds data)
- `set_disk` (changes cost)

Principle: anything that changes state, deletes data, modifies memory,
installs code, or spends money requires approval. Read-only actions never do.

### 2.7 Memory
- Guidelines file becomes the durable taste memory. It is currently empty
  because the user has not yet given feedback — that is expected, not a flaw.
  It will be populated through the agent's feedback loop once the agent is
  built.
- A lightweight session memory records what the AI did this session so it can
  reference its own prior actions.

### 2.7b AI-driven recipe auto-completion (user mandate)
When the user imports an image/video from Civitai, the embedded metadata is
often incomplete (missing download URLs, missing model types, missing custom
nodes, missing settings). The AI must AUTONOMOUSLY complete the recipe:

- On every import, the backend hands the extracted recipe draft to the AI.
- The AI uses its web-search / Civitai-resolve / node-pack tools to find the
  missing data (e.g. resolve a model name to its real download URL, find the
  pack that provides a missing node, fill missing settings).
- The AI fills in what it can with high confidence and flags anything it
  cannot verify, so the user only reviews the AI's work instead of searching
  manually.
- This is a READ-ONLY enrichment of the import draft — the user still approves
  the final recipe before it is saved. No money is spent.

### 2.7c Recipe source-image storage (user mandate)
Each recipe must remember WHICH image/video it came from, so the user can see
the source when viewing recipe details:

- The recipe stores the source image's filepath (and/or a copy of the image).
- The recipe detail/edit view shows the source image so the user knows what
  the recipe produced.
- This REQUIRES the recipe Edit button to work reliably. The Edit modal must
  open, show the source image + all recipe data, and save changes correctly.
  This is a hard requirement for the UI rebuild — all recipe functionality
  (import, view, edit, use, delete) must work end-to-end.

### 2.7a Guidelines assessment (user asked: are they well-designed?)
- The META-GUIDELINES are well-designed for an AI to follow: a clear
  episode-processing loop, "qualities not configurations," specifics-as-
  anchors, context-splitting, confidence tags with movement rules, consent/
  consumption lifecycle, and editing mechanics. Keep them as detailed as they
  are.
- The learned-guideline sections are empty placeholders — expected, since the
  user has not yet given feedback. They will fill through the feedback loop.
- IMPROVEMENT: add an "application" note so the AI actively USES confirmed
  taste during generation (bias prompt/settings toward confirmed preferences),
  not only when learning. The current file only teaches the learning process,
  not the application process.

---

## 3. How to test the agent in real life

Per AGENTS.md rule 8a, the USER runs all tests in the app. Each scenario
targets one agent capability. The user runs these in the actual app.

### Test 1 — Minimal-input generation (tests plan assembly + autonomy)
- Step → Type: "Generate a cinematic portrait of a woman in warm evening light, photorealistic."
- Expected → The AI asks nothing (or one short question), assembles a full
  algorithm (prompt → negative → model → settings → GPU → launch → generate),
  shows it once, and on approval runs it to completion.
- Failure → It asks many questions, or proposes a partial plan, or stops after
  launch without generating.

### Test 2 — Missing custom node (tests error resolution + web research)
- Step → Use a workflow that references a node the pod doesn't have, so
  generation fails with "missing node 'X'".
- Expected → The AI auto-diagnoses, searches the web/registry, proposes
  add_custom_node, and retries — without the user doing anything.
- Failure → It stops, or tells the user to fix it manually, or proposes a
  wrong pack.

### Test 3 — Missing model (tests diagnosis)
- Step → Launch with a recipe that has a missing download link, so the pod has
  0 checkpoints.
- Expected → The AI reads the log, identifies the missing model, and proposes
  the fix (add_model / complete the link).
- Failure → It proposes a generic retry that fails again.

### Test 4 — Ambiguous request (tests clarifying vs guessing)
- Step → Ask "make me an image" with no detail.
- Expected → The AI asks one short clarifying question (subject/style/mood)
  instead of inventing a prompt.
- Failure → It generates a random image without asking.

### Test 5 — Unknown fact (tests research confidence)
- Step → Ask something the AI doesn't know (e.g., "which pack provides node X").
- Expected → It searches, states what it found, and only then proposes.
- Failure → It guesses or refuses.

### Test 6 — Feedback learning (tests memory)
- Step → Generate, rate the image (e.g., "too dark, stiff pose"), then ask for
  a similar image.
- Expected → The AI applies the learned preference (brighter, more natural
  pose) in the new plan.
- Failure → It ignores the feedback and repeats the same settings.

### Test 7 — Real-time error recovery (tests the observe→act loop)
- Step → Trigger a generation that fails mid-run (e.g., a bad setting).
- Expected → The AI detects the failure, diagnoses, and proposes a corrected
  plan automatically.
- Failure → It stops silently or gives a generic error message.

### Test 8 — Recipe auto-completion (tests AI-driven import enrichment)
- Step → Import a Civitai image whose metadata is missing download URLs and a
  custom node.
- Expected → The AI autonomously resolves the missing URLs and node pack, fills
  the recipe draft, and flags only what it cannot verify. The user reviews and
  saves.
- Failure → The AI leaves the recipe incomplete, or the user must search
  manually.

### Test 9 — Recipe source image + Edit button (tests recipe UI)
- Step → Import a recipe, then click Edit on its card.
- Expected → The Edit modal opens, shows the source image the recipe came from,
  shows all recipe data, and saves changes correctly.
- Failure → The Edit button does nothing, the source image is missing, or
  changes do not save.

---

## 4. Decisions locked in (user input)
- **No image vision.** The model cannot see images; the user's feedback is the
  quality signal. Not treated as a flaw.
- **Event listeners adopted.** The AI can register conditions on app state and
  act autonomously when they fire (approved once, removable, billing still
  gated).
- **Expanded app control.** The AI drives essentially the whole app, not just
  the generation form.
- **Taste memory is expected-empty.** It will be populated through the agent's
  feedback loop once the agent is built.

## 5. Remaining open questions
- Approval granularity: approve the whole algorithm once (including billing),
  or always confirm before each billing step? (Default: whole algorithm once,
  billing visible.)
- Should the AI run experiment batches autonomously, or always ask first?
  (Default: always ask.)
- How should listeners be surfaced in the UI (a dedicated "Active listeners"
  panel with enable/disable/remove)?
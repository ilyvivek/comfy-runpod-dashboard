# Context-Fetch Redesign — full design plan (BRAINSTORM — nothing implemented)

Status: design only, 2026-09-25. Companion file: [`plans/current_prompt_exact_dump.md`](current_prompt_exact_dump.md) (what is sent today, exactly). Implementation happens in a NEW conversation after the user approves this design.

## User decisions locked in this brainstorm (2026-09-25)

1. **Cost over latency:** the user accepts extra round-trip response time if it cuts token cost.
2. **History is ALWAYS sent** — never fetched. It is the conversation itself.
3. **Fetches are allowed beyond the request-type map** — the map lists REQUIRED fetchers per request type; the AI may always fetch more.
4. **The fetcher catalog must cover 100% of local data** — everything reachable.
5. **No safety net** — no app-side request-type detection or auto-attach. The AI decides; under-fetching is addressed by prompt design (over-fetch bias), not app guards.
6. **Two-phase is MANDATORY for every request** — phase 1 thinks through what info is needed and plans fetches (may fetch nothing); phase 2 executes with the results.
7. **Over-fetch bias** — design must bias toward fetching more rather than missing something.
8. **No truncation caps** — a fetch returns full data; the only bound is a generous loop guard against infinite ping-pong.
9. **Distilled taste profile REMOVED from the snapshot** — the taste profile lives exclusively in its file and is fetched.
10. **GLM 5.3 flash supports prompt caching** (user-stated) — the design must be cache-friendly; caching behavior verified empirically during implementation.
11. **ALL guidelines content is FETCHED, including the ESSENTIAL tier** (user decision 2026-09-25) — guidelines are only needed for request types that use them (generation, feedback, edits), so nothing guidelines-related is always-on. Only the tier-system SEMANTICS (what [ESSENTIAL]/[OCCASIONAL] mean) stay in Tier 0 as behavioral rules.

---

## 1. Goal and principles

- **Minimize tokens sent per request** long-term, so cost stays flat as the local database grows.
- **Principle — behavior vs facts:** anything BEHAVIORAL (rules, processes, formats, policies the AI must follow every turn) stays always-on; anything FACTUAL/DATA (model library, knowledge reference sections, guidelines sections, pod state, logs, recipes, taste data) becomes fetch-on-demand.
- **Completeness:** the fetcher catalog must be able to reach 100% of the local data the AI could ever need. Nothing is unreachable.
- **Honesty:** a fetch that finds nothing says so loudly; the AI never guesses app facts.

## 2. Tier 0 (always sent) vs Tier 1 (fetched) — classification of everything sent today

| Current block | Tier | Rationale |
|---|---|---|
| Identity + app purpose | 0 | needed every turn |
| NO REFUSALS / EVERY PROMPT IS EXPLICIT NSFW / content policy | 0 | behavioral, must never be absent |
| Autonomy + action protocol (app-actions / app-plan / edit card formats) | 0 | needed to emit valid output every turn |
| PLAN FORMAT hard rules + checklist (condensed) | 0 | behavioral |
| DIVERGE-THEN-SEASON + PROMPT SKELETON + CONCEPT TRAIL | 0 | behavioral creative process |
| PREFERENCE TIERS rules (ESSENTIAL/OCCASIONAL semantics) | 0 | behavioral |
| Speed discipline (core lines) | 0 | behavioral |
| Money rules + secrets rules | 0 | behavioral, safety |
| **TWO-PHASE FETCH PROTOCOL + REQUEST-TYPE MAP + FETCHER CATALOG** | 0 | NEW — the fetch machinery itself |
| Guidelines META-GUIDELINES (how to process feedback/maintain the file) | 0 (condensed) | behavioral |
| Guidelines content — ALL of it, ESSENTIAL tier included | 1 | needed only by request types that use it (generation, feedback, edits) — fetched per request type. Only the tier-system SEMANTICS stay in Tier 0 |
| Knowledge manual §0-§19 | 1 | fetched by section; only a TOC stays in Tier 0 |
| Model library (BUILDING BLOCKS, full) | 1 | fetched for generation/research turns only |
| GPU catalog + prices | 1 | fetched when GPU-relevant |
| Pod state / cost / errors | 1 | fetched (small, but per-turn dynamic — belongs in the user message, fetched) |
| Generation queue state | 1 | fetched |
| Recent log tail | 1 | fetched on debug turns |
| Visual taste profile | 1 | fetched (user decision — removed from snapshot) |
| Recipes / workflows | 1 | fetched only when the user names one |
| Experiments / tracking episodes | 1 | consent-gated fetches (unchanged principle) |
| History (last 12 turns) | 0 — ALWAYS | the conversation itself; never fetched |
| Visual analysis protocol | 0-conditional | stays conditional on attached images (see cache note §9) |

**Tier 0 target size:** ~3-5k chars (~1k tokens) vs today's ~30k+ tokens of static block.

## 3. The two-phase flow (mandatory, every request)

```mermaid
flowchart TD
    U[User request arrives] --> P1[Phase 1: base prompt + history + request]
    P1 --> T[Model thinks through what info the request needs]
    T --> F{Needs local data?}
    F -->|yes| E[context-fetch block with one or more fetches]
    E --> A[App executes fetchers locally - no AI cost]
    A --> R[Results appended as a user message]
    R --> M{Enough info?}
    M -->|no - fetch more| E
    M -->|yes| P2[Phase 2: act - reply + app-plan or app-actions or edit cards]
    F -->|no data needed| P2
```

- **Phase 1 and phase 2 are ONE model turn with internal round-trips** (the exact mechanism the web-tool loop already uses) — NOT two separate API calls. The model's reasoning before its first fetch block IS phase 1; after results arrive it continues into phase 2. This avoids a extra full-prompt call.
- Phase 1 output discipline: the model's FIRST visible line states the detected request type and the fetches it is making (or "no fetches needed — answering from base knowledge"). This line is the fetch receipt's anchor and makes under-fetching visible.
- **Fetching nothing is legal** — but only when the request type's map says no fetches are required AND the model can answer fully from Tier 0 + history. The over-fetch bias rule governs the doubt case.
- The same flow applies inside the agent loop: each step and each self-correct round can fetch before acting.

### Over-fetch bias (prompt rules)

- "When in doubt whether a piece of local data is relevant — FETCH it. A wasted fetch costs a little; a missing fact produces a wrong answer or a hallucination."
- "Never answer a question about app data (models, settings, pod, queue, guidelines, taste, recipes, history) from memory or assumption. Fetch it or say you don't have it."
- "If a fetch returns fewer results than expected or an empty result, say so explicitly and either refine the query or proceed while stating the gap."

## 4. The context-fetch block (format)

Mirrors the existing ```web-tool block exactly (proven machinery):

````text
```context-fetch
{"fetches": [
  {"models_search": "photorealistic skin texture checkpoint"},
  {"guidelines_section": "Subject & anatomy priorities"},
  {"taste_profile": ""},
  {"pod_state": ""}
]}
```
````

- Multiple fetches per block (one round-trip covers many needs).
- The app executes all fetches locally (pure Python, no AI, no cost), appends ONE user message with all results (labeled per fetcher), and re-calls.
- **Loop guard (not an information cap):** generous — 8 fetch rounds per turn. Hitting it logs loudly `[ContextFetch] round cap reached`. There is NO truncation of fetch results; fetchers return complete data for their scope. The only "size" control is fetcher granularity (e.g. knowledge is fetched per section, not as one 2,765-line dump) — and the AI can always fetch more sections.
- Results messages use the same shape as web-tool results: "Context fetch results (read-only, already executed for you): ..." + per-fetcher labeled blocks + "Fetch more with another ```context-fetch block, or give your final answer now."
- Fetch results stay in the conversation for subsequent rounds within the turn (and are part of the cache prefix for those rounds).

## 5. The complete fetcher catalog (100% coverage of local data)

Every piece of local information the app holds, with its fetcher. **This catalog is printed in Tier 0** so the AI always knows what exists.

| Fetcher | Input | Returns |
|---|---|---|
| `pod_state` | — | pod status, GPU, cost rate, runtime/idle, ComfyUI URL, last generation error |
| `gpu_catalog` | optional filter | GPU list + prices (informational) |
| `gpu_preferences` | — | favorites + blacklisted pairs (USER-OWNED, informational) |
| `models_library` | optional type filter | the full BUILDING BLOCKS list (all types, shuffled, with URLs + knowledge lines) |
| `models_search` | free-text query | fuzzy ranked matches across all model types + settings, with total-match count |
| `model_get` | filename | one model's full record (URL, type, loader, knowledge line, dead-URL flag) |
| `settings_library` | optional key | the settings building blocks |
| `guidelines_toc` | — | section list of the guidelines file |
| `guidelines_section` | section name | the full verbatim section |
| `guidelines_essential` | — | the ESSENTIAL tier lines only |
| `knowledge_toc` | — | the knowledge manual's section list (cheap index) |
| `knowledge_section` | section number/title | the full verbatim section |
| `taste_profile` | — | the full distilled visual taste profile from the file (replaces the snapshot injection) |
| `taste_calibration_log` | — | consent-gated (existing request_visual_log semantics) |
| `recipes_list` | — | recipe ids/names only (no contents) |
| `recipe_get` | recipe id/name | full recipe (models, settings, prompt, notes) |
| `queue_state` | — | generation queue jobs (same shape as today's snapshot section) |
| `logs_tail` | optional count | recent app log lines (AI-behavior-filtered) |
| `pod_logs` | pod id/timestamp | archived pod-side logs |
| `image_metadata` | filename | one image's full metadata (models, settings, experiment link) |
| `images_recent` | optional count | recent outputs list (filenames + dates, no contents) |
| `experiments_history` | — | experiment groups summary |
| `experiment_get` | group id | full group (runs, images, variables) |
| `tracking_episode` | filename | consent-gated episode (existing semantics) |
| `blacklist_status` | — | count only (names never shown) |
| `stall_history` | filename | stalled URLs for a model |
| `nodes_search` | node class name | custom-node registry lookup |
| `env_status` | — | which tokens are configured (never the secrets) |
| `web_search` / `web_fetch` / `web_node_pack` / `web_model_info` | query/url/filename | the EXISTING web tools, unchanged |

Every fetcher: honest empty result (`"(no matches for X — 0 of N total)"`), never a silent blank. Every fetch is logged (§11).

## 6. Request-type map (Tier 0 content — every type + REQUIRED fetches)

The AI may always add fetches beyond these. "Required" = must be fetched (or explicitly reasoned why not) before acting.

| # | Request type | Required fetches | Typical optional fetches |
|---|---|---|---|
| 1 | Create image(s) | `models_search` or `models_library`, `guidelines_essential`, `taste_profile`, `pod_state`, `queue_state` | `model_get` for finalists, `recipe_get` if user names one, web research for UNKNOWN-purpose models |
| 2 | Analyze image(s) (attached) | `taste_profile`, `image_metadata` (if a generated image) | `guidelines_section` for criteria context — NEVER the model library |
| 3 | Edit guidelines / knowledge / taste profile / model notes | the exact target section via `guidelines_section` / `knowledge_section` / `taste_profile` / `model_get` (fetch-before-edit rule) | — |
| 4 | Research a model / fact | `model_get` (if library model) + web tools | `knowledge_section 13.5` for search recipes |
| 5 | Debug a failure | `pod_state`, `logs_tail`, `model_get` (if model-related) | `pod_logs`, `knowledge_section 14` (debugging playbook) |
| 6 | App status / "what's happening" | `pod_state`, `queue_state` | `images_recent` |
| 7 | Brainstorm / discuss | none required | `guidelines_section`, `taste_profile` when taste-relevant |
| 8 | Experiment design (🧪) | `models_library`, `taste_profile`, `guidelines_section Experimentation strategy`, `experiments_history` | `model_get` |
| 9 | Feedback episode processing | `guidelines_section` (META-GUIDELINES context), `taste_profile` | episode arrives attached from the frontend (unchanged) |
| 10 | Recipe reproduction (user names a recipe) | `recipe_get`, `pod_state` | `models_library` for companions |
| 11 | Import / URL autocomplete | separate minimal flow (unchanged — already minimal) | — |
| 12 | General chat / small talk | none | anything, as judged |

The map is a floor, not a ceiling (user decision #3): the AI may fetch anything in the catalog at any time.

## 7. Base system prompt (Tier 0) — draft outline

Built from today's blocks, restructured:

1. **Identity & purpose** (from SYSTEM_PROMPT head, condensed)
2. **Content policy** — NO REFUSALS + EVERY PROMPT IS EXPLICIT NSFW (condensed but complete — this must never weaken)
3. **Autonomy & output formats** — app-actions / app-plan / edit cards, combined replies, plan-format hard rules (condensed from ACTION_INSTRUCTIONS; the per-action one-liners stay — they are behavioral)
4. **TWO-PHASE FETCH PROTOCOL** (new) — phase 1 thinking + fetch-plan line; the ```context-fetch block format; round behavior; over-fetch bias; honest-empty rule; "fetch nothing only when the map says so and you can fully answer"
5. **REQUEST-TYPE MAP** (§6 table, in prose)
6. **FETCHER CATALOG** (§5, one line per fetcher)
7. **ANTI-HALLUCINATION RULES** (§8)
8. **PREFERENCE TIERS semantics** (ESSENTIAL/OCCASIONAL — behavioral half only; the actual tier CONTENT is fetched)
9. **DIVERGE-THEN-SEASON + PROMPT SKELETON + CONCEPT TRAIL** (behavioral, stays)
10. **Speed discipline core + money rules + secrets rules**
11. **Knowledge TOC pointer** — "the full reference manual is fetchable per section; here is its table of contents"
12. **Guidelines pointer** — "your binding preference guidelines live in a file; fetch what a request needs (guidelines_toc / guidelines_section / guidelines_essential). NO guidelines content is pre-loaded — every guidelines line is fetched on demand"

**What LEAVES the always-sent prompt:** the knowledge manual body (2,765 lines), the guidelines body (except ESSENTIAL), the model library, the GPU catalog, the log tail, the taste profile, the queue listing, the form-state dump. All become fetchers.

**Cache note:** the visual-analysis protocol's conditional append toggles the system prefix — during implementation, evaluate moving it to the user-message side (or always-on) so the static prefix stays byte-identical for the provider cache.

## 8. Hallucination prevention (design)

1. **Hard rule in Tier 0:** app facts (model filenames, URLs, settings values, pod state, queue, user data) must come from a fetch in THIS conversation. Never from memory or inference. World knowledge (what a "rim light" is) is fine; app facts are not.
2. **Grounding:** when the reply cites app data, it must trace to a fetch result. The fetch receipts make this auditable in the log.
3. **Honest absence:** fetchers report "0 of N" loudly, so absence is distinguishable from hiding.
4. **Server-side validation stays** (last line of defense, already exists): add_model URL/filename validation, model-type validation, edit `find`-verbatim checks, already-applied guards. The app never trusts an invented identifier.
5. **Fetch-before-edit:** an `edit` action's `find` must be verbatim from a fetch in the same conversation (reconciles the "only edit text you were shown" rule with fetch-first).
6. **Confusion ledger unchanged:** if the AI is unsure what something is, it logs `[Assistant] CONFUSION:` as today.

## 9. Prompt caching (GLM 5.3 flash) — integration

- **Mechanism to verify empirically during implementation (do not assume):** log OpenRouter's `usage` fields per request (e.g. cached-token counts when the provider reports them) and confirm cache hits on identical prefixes. If the provider requires an explicit flag, add it then.
- **Cache-friendly structure rules the design already satisfies:**
  - Static Tier 0 sits FIRST in the system message and never changes per turn → maximal cacheable prefix.
  - History is append-only and byte-identical across turns → the growing prefix stays cached.
  - Per-turn dynamic data (fetch results, snapshot replacements) lives in the NEWEST user message → never pollutes the prefix.
  - The visual-analysis protocol's conditional system-prompt append BREAKS the prefix on image turns — implementation should move it to the user-message side (or accept the miss; decide during implementation with cache evidence).
  - Model switches reset the cache (inherent; the ⚙ dropdown is the user's lever).
- **Effect on round-trips:** within a turn, each fetch round re-sends the prefix — with caching, those repeats are cheap. This is what makes the user's "latency-tolerant, cost-minimizing" trade work.

## 10. Taste profile rework (user decision #9)

- Remove `render_profile_for_snapshot()` from `_build_state_snapshot` entirely.
- The distilled profile lives ONLY in `visual_taste.json`; new fetcher `taste_profile` returns it.
- The calibration log stays consent-gated (`taste_calibration_log`).
- Consequence: every generation/analysis turn fetches the profile (one extra round-trip) — accepted per user decision #1.

## 11. Fetch receipts & measurement

- **Log receipt per fetch:** `[ContextFetch] <fetcher> query="<q>" -> <n> results, <chars> chars (turn <id>, round <r>)` in `dashboard.log`.
- **Turn summary receipt:** `[ContextFetch] turn <id>: <n> fetch(es), <rounds> round(s), <total chars> fetched; request type=<detected>`.
- **Optional UI:** a small collapsible line under the AI reply — "🔍 Fetched: models_search (12) · guidelines_section · taste_profile" — transparency + tuning aid (glassmorphic, per style rules).
- **Before/after measurement:** log the assembled payload char count per request today vs after the redesign (the log already prints turn counts; add char counts) so the savings are provable.

## 12. Anti-bias shuffle preservation

- `models_library` / `models_search` shuffle their returned subset fresh per fetch (same `random.shuffle` discipline as today's snapshot) and state "order is random" in the result.
- The MANDATORY READING RULE moves into the fetcher's output header: read every fetched entry before selecting; fetch more (other type / refined query) if the subset is insufficient.

## 13. Agent-loop integration

- `_call_model` uses the same Tier 0 + fetch machinery (one shared prompt-assembly module so chat and agent loop can never drift).
- Self-correct calls may fetch (e.g. `logs_tail`, `model_get`) before proposing fixes; the live-snapshot dump in the self-correct prompt is replaced by fetches.

## 14. Files to touch (implementation conversation)

- `backend/assistant.py` — Tier 0 prompt rebuild, fetch-block parser + executor loop, snapshot slim-down, receipts logging
- NEW `backend/context_fetchers.py` — the fetcher catalog (pure functions, unit-testable)
- `backend/agent_loop.py` — shared prompt assembly + fetch loop in steps/self-correct
- `backend/visual_taste.py` — profile fetcher (snapshot injection removed)
- `backend/assistant_knowledge.md` + `backend/assistant_guidelines.md` (+ dist copies) — document the new protocol; knowledge TOC extraction
- `frontend/app.js` — optional fetch-receipt line under replies
- `scripts/verify_built_exe.py` — new markers
- `scripts/build_exe.bat` — hidden-import for the new module

## 15. Test plan (user-run, per rules)

- Create image → phase-1 line names the request type + fetches; model library NOT in the prompt (verify from log char counts); image generates as before.
- Analyze image → NO model-library fetch; taste profile fetched; analysis quality unchanged.
- "What models do you see?" → the AI fetches the library and reports it (proves fetch works); ask again with a different phrasing → consistent.
- Edit a guideline → the AI fetches the section first, then the edit card's `find` matches verbatim.
- Debug a fake failure → `pod_state` + `logs_tail` fetched; diagnosis quality unchanged.
- Token accounting → compare logged payload chars before/after across the same request types.

## 15a. Local data storage for the fetch layer (user question 2026-09-25)

**Principle: the EXISTING files stay the source of truth — granularity comes from the fetcher layer, not from restructuring storage.** The data already lives in well-defined files next to the exe:

| Data | File today | Fetcher granularity |
|---|---|---|
| Model library + recipes + model knowledge | `recipe_library.json` (models map + recipes) | `models_library` / `models_search` / `model_get` / `recipe_get` — JSON queried directly, per-model or per-recipe |
| Guidelines | `assistant_guidelines.md` | `guidelines_toc` / `guidelines_section` / `guidelines_essential` — split by `##` headers at load time |
| Knowledge manual | `assistant_knowledge.md` | `knowledge_toc` / `knowledge_section` — split by `##`/`###` headers |
| Visual taste profile | `visual_taste.json` | `taste_profile` — read whole (it is small) |
| Experiments | `experiment_history.json` | `experiments_history` / `experiment_get` — per group |
| GPU prefs / stats / cooldowns | `gpu_preferences.json` / `gpu_stats.json` / `gpu_cooldowns.json` | `gpu_preferences` / (stats stay USER-ONLY — never fetched) |
| Blacklist / stall history | `model_blacklist.json` / `stall_history.json` | `blacklist_status` (count only) / `stall_history` per filename |
| Queue / pod state | in-memory (runpod_manager, generation_queue) | `queue_state` / `pod_state` — live reads |
| Tracking episodes / feedback | model_tracking data | `tracking_episode` (consent-gated) |
| Image metadata | PNG chunks + `recent_generations` | `image_metadata` per filename |

- **Markdown section index:** a tiny in-memory index (header → text span) built once at startup and refreshed when the file's mtime changes — this is what makes `guidelines_section` / `knowledge_section` cheap and exact. No new on-disk format needed.
- **Why not a database:** the files are already user-editable, backed up (`data_backup.py`), and synced into the exe bundle. A fetcher layer over them keeps ONE source of truth. If a file's structure ever becomes a limit, THAT is when storage changes — not now.
- **Rule for the implementation:** every fetcher reads its own file/module directly; no fetcher may hardcode a copy of the data (single source of truth, or edits via the `edit` action would drift from what fetches return).

## 15b. Prompt skeleton & feedback criteria — where they live and how the AI gets them

- **PROMPT SKELETON** (the element-category checklist every prompt must address): it is a BEHAVIORAL process rule → **stays in Tier 0** (it is needed on every generation turn and is part of the reply format, not data). Its storage today is the system-prompt text in `backend/assistant.py` + knowledge §PROMPT SKELETON + the guidelines "Prompting notes" section; in the redesign the rule text lives in Tier 0 and the AI's own prompting lessons remain in the guidelines file (fetched via `guidelines_section` when needed).
- **FEEDBACK CRITERIA** (the per-criterion list the visual analysis must predict against): rendered LIVE from `backend/model_tracking.py get_feedback_criteria()` — data, not behavior → **fetched** (new fetcher `feedback_criteria`), and it also rides inside the visual-analysis protocol block on image turns (that block is already conditional on attached images). The criteria list must always match the feedback window 1:1 — the fetcher guarantees it by reading the same source.

## 16. Open questions for the user before implementation

1. Confirm the Tier 0 contents list (§2) — especially that the condensed content-policy block is acceptable vs today's full wording.
2. Loop guard at 8 rounds OK? (Not an information cap — just anti-ping-pong.)
3. Should the fetch-receipt line be visible in the chat UI, or log-only?
4. Move the visual-analysis protocol out of the conditional system-prompt append (cache-friendliness) — yes/no?
5. Should `models_library` (full list) remain available as one fetch, or only `models_search` + per-type fetches? (Full-list fetch = today's cost; search = the savings.)
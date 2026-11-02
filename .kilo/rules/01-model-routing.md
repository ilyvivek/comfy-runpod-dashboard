# Kilo Model & Provider Routing (ALWAYS APPLY)

This file governs HOW the model and provider are chosen, and is the companion to
the cheapest-model trigger and the cost & quality confirmation sentence in
`.roo/rules/AGENTS.md` §25.1–§25.2. It is NOT injected automatically — read it on
demand when a task needs the full routing procedure.

---

## 1. The user's model list (USER-OWNED — EDIT ONLY ON EXPLICIT PERMISSION)

The user keeps a short list of models they actually use. **The list is the
user's, not the agent's.** It is the universe the agent searches (the
price check — run ONLY on the user's explicit request, §3 — queries exactly
these models), the source of
the default model, and the resolution table for "use X" requests.

**THE AGENT HAS NO AGENCY OVER THIS LIST.** It MUST NOT add, remove, reorder,
or re-tier a row on its own initiative. Concretely, NONE of these authorize a
list edit:
- the user used a model in a session that is not on the list;
- the user asked to switch to a model for one task;
- the price check found a cheaper endpoint for a listed model (that
  changes the PIN, never the ROWS);
- a model looks attractive, newer, or cheaper than something on the list.

**A row is added, removed, or reordered ONLY when the user says so in their
own words** — e.g. "add X to my model list", "drop Y from the list", "make Z
my default", "reorder the list". When the user grants permission, make the edit
in the SAME turn (one table edit, no separate commit) and state plainly which
row changed. If the user uses an unlisted model and it seems worth keeping,
**mention it once and ASK — never write it in.** An unlisted model may still be
USED for the request the user made (§2); that is not permission to add it.

This is the list as of 2026-10-20.

| Tier | Model (OpenRouter id) | Preferred endpoint | Why | Vision? |
|---|---|---|---|---|
| A — default workhorse | `deepseek/deepseek-v4-flash-0731` | `open-inference/fp4` | Cheapest output of all 26 endpoints ($0.12/1M out, $0.00688/1M in); 1.05M ctx; reasoning efforts none/low/high/max | ❌ Text only |
| B — newer flash | `deepseek/deepseek-v4.1-flash` | `open-inference/fp4` | OpenInference is cheapest on input, output AND cache for this model | ✅ Images (`text+image→text`) |
| C — alternate family | `z-ai/glm-5.3-flash` | `open-inference/fp4` | OpenInference cheapest on all three axes; 1.05M ctx | ✅ Images + Video (`text+image+video→text`) |
| D — free | `kilo/deepseek/deepseek-v4-flash-0731` | Kilo Gateway | Same model at zero cost through the Kilo Gateway; use when cost is the only constraint | ❌ Text only |

Reasoning effort available on the DeepSeek V4 family: `none`, `low`, `high`,
`max` — selected as `provider/model#<effort>`.

**Cost rule:** the preferred endpoint for every model above is `open-inference/fp4`
because it is the cheapest (or tied-cheapest) on input, output, and cache-read
simultaneously. Keep it pinned unless the user names a different provider. The
price check may change a PIN (the endpoint a listed model is sent to); it may
never change the ROWS.

---

## 2. When the user names a model and/or a provider — the exact procedure

The user selects models in plain language ("use deepseek v4.1 flash", "switch to
glm 5.3 flash", "set deepseek v4 flash on open inference fp4", "use the cheapest
one"). **The model picker in the interface is USER-INTERACTIVE ONLY: the agent
cannot drive it and must never claim it did.** What the agent CAN do is write
the selection into the Kilo config, which becomes the default for the next
session; the user then picks it in the interface.

So the procedure is ALWAYS these four steps, in this order:

1. **RESOLVE** the request to an exact `provider/model` id using the table in
   §1 (and §5 for names that are not listed). If the user named a provider or a
   quantization, resolve it to an exact OpenRouter endpoint slug
   (`open-inference/fp4`, `deepinfra`, `relace`, `together`, …).
   **A model the user names but that is NOT on the list is still honored for
   that request — it is simply not written into the list (§1).**
2. **WRITE** the selection into `.kilo/kilo.jsonc` (project root):
   - `"model": "<provider>/<model>"` — append `"#<effort>"` when the user asked
     for a specific thinking effort (e.g. `openrouter/deepseek/deepseek-v4-flash-0731#high`).
   - For an OpenRouter endpoint pin, add or update:
     `"provider": { "openrouter": { "models": { "<model>": { "options": { "provider": { "only": ["<endpoint-slug>"] } } } } } }`
   - Every other key in that file stays exactly as it is — never drop the
     existing `model`, `instructions`, or provider blocks while editing.
3. **TELL THE USER** in one short line which model is now configured and that
   they must switch to it themselves, e.g.:
   > Model set to `openrouter/deepseek/deepseek-v4-flash-0731` (pinned to
   > `open-inference/fp4`) in `.kilo/kilo.jsonc` — pick it in the model picker
   > (Ctrl+P → Models, or `/models`) to use it now.
4. **NEVER** claim the interface was switched, and never say "I switched the
   model". The config write + the one-line instruction IS the whole action.

**If the requested model or provider does not exist**, say so plainly in one
line, name the closest match from §1, and ask which one to use — do not silently
substitute a different model.

**If the user asks for a model that is not in the OpenRouter catalog**, register
it as a custom model in `.kilo/kilo.jsonc` under
`provider.openrouter.models["<id>"]` with `name`, `id`, `tool_call`,
`reasoning`, and `limit` (`context` + `output`) — a model with `limit.context`
of 0 disables compaction and is a bug; see the Kilo "Custom Models" docs.

---

## 3. The cheapest-model cost check (RUN ONLY WHEN THE USER ASKS — 2026-10-23)

The user isolated this feature on 2026-10-23: the cheapest-model lookup is NOT
a start-of-conversation step anymore. The search runs ONLY when the user
explicitly requests it — "find the cheapest model", "cheapest model", "what's
the cheapest endpoint", or any clear variant. **When the user does NOT request
it, the AI proceeds with that conversation's actual request normally: no price
check, no config write, no model statement, no stop-and-wait.** The ONLY thing
that is always mandatory is the §0b cost & quality confirmation sentence —
which is stated in every conversation whether or not the check was requested.

When the user DOES request the check, this section's procedure runs in full:

**THE SEARCH UNIVERSE IS EXACTLY THE MODELS IN §1 — NOTHING ELSE.** The check
compares the PROVIDERS for each listed model; it never introduces a model that
is not on the list, and it never adds one (§1). If the check turns up a cheaper
model that is not listed, mention it once and ask whether to add it — do not
switch to it on your own.

**OUTSIDE-LIST SEARCH (2026-10-23) — ONLY when the user explicitly asks.** The
script accepts a `--models "author/slug,author/slug"` override that prices
models NOT on the §1 list (e.g. the user names a new model and wants to see
what it would cost). Rules: (1) it runs ONLY on the user's explicit request —
never on the AI's own initiative to "widen" the check; (2) the results are
REPORTED, never written into the list (§1, user-owned); (3) the config is not
rewritten for an unlisted winner unless the user explicitly asks to use that
model. An unlisted model the user asks to USE is honored for that request
without being added to the list (§1).

**ONE command does the whole lookup** (one request per model, no guessing) —
run the helper script from the project root:

```powershell
powershell -ExecutionPolicy Bypass -File .kilo/tools/cheapest-model.ps1
```

It prices ONE SIMULATED CONVERSATION for EVERY OpenRouter endpoint of EVERY
model in the list (§1, tiers A–C) using the REAL cost data in the ledger
(`scripts/token-usage.jsonl` — per conversation: the model, provider, steps,
the token breakdown, the price actually paid, and the task/outcome; maintained
by `scripts/token-tracker.js` at the end of every task, §0c). **IT CRUNCHES THE
REAL NUMBERS, IT DOES NOT GUESS:** a model that has real conversations in the
ledger is priced with its OWN observed average tokens per conversation (so a
model that burns fewer tokens/steps wins even at a higher $/1M — the user's
exact point), and only a model with no history falls back to the global
average mix (or the seed 898k in / 10.8M cache / 19.7k completion when the
ledger is empty — and the script SAYS SO). Each model is priced at its OWN
observed conversation size (so a model's token appetite is folded in); an
optional `--prior K` shrinks a low-sample model toward the global mix (default
0 = raw mean). **THE LIMIT:** a model used for only one kind of work has an
average that reflects the TASKS, not the model — compare like-for-like via the
ledger's `taskType`. **THE COST MODEL IS VALIDATED
(2026-10-24):** `cost = input*$prompt + cacheRead*$cache_read + (output +
reasoning)*$completion` — REASONING IS BILLED AT THE COMPLETION RATE (this
reproduced the user's real $0.101408 to 6 decimals). A price computed without
`reasoning` is WRONG.

**TWO BASES, ALWAYS REPORTED (2026-10-24, the user's apples-to-apples question):**
a cross-model price comparison must hold SOMETHING constant, and there are two
honest choices — (1) **SAME-SIZE**: one shared token profile for every model, a
pure RATE comparison for an identical amount of text; (2) **SAME-WORK**: each
model priced at its OWN observed size, the real cost per conversation (fair
only when the models did comparable tasks). The script prints BOTH and names
the winner under each; when they disagree, the SAME-WORK winner needs fewer
tokens/steps for the work and the SAME-SIZE winner is simply cheaper per unit
of text. The ledger's `taskType` is the like-for-like unit. **A model with NO
ledger history has no same-work number at all** — its mix is BORROWED from its
vendor siblings (or the global average), so it is a PROJECTION and is EXCLUDED
from the SAME-WORK winner; only a model that has actually been used can win that
basis (fixed 2026-10-24: a never-used model had been "winning" SAME-WORK with a
borrowed-token figure that looked like a measurement). **TOKEN COUNTS DO NOT
TRANSFER BETWEEN MODELS (2026-10-24):** a model's reasoning tokens and its step
count are its OWN, so borrowed counts are a placeholder, NOT an estimate — they
are never ranked and are shown apart as "PROJECTIONS — NOT COMPARABLE". The
SAME-SIZE basis is legitimate precisely because its profile is a FIXED yardstick
applied identically to every model (a pure rate comparison, never a prediction
of a model's usage); only the probe (an identical measured task) or a model's
own real conversations can tell you its real token appetite. The tracker also
offers `--report --by-task` (model × task), `--verify` (flags a mistyped total
or wrong provider), `--predict` (projects the next conversation), `--csv`; and
every `--add` writes a backup to `scripts/ledger-backups/` (the ledger itself
is gitignored, so the backup is what keeps the long-term history from being a
single un-backed-up file).

**COLD START (2026-10-24):** a model with NO ledger history cannot have its token
appetite estimated — the script uses its VENDOR siblings' mix, then the global
mix, and LABELS the placeholder. The SAME-SIZE basis needs no history at all,
so a never-used model is still ranked fairly on rate; only its SAME-WORK number
is a guess. A model that HAS history is the only one whose SAME-WORK estimate is
real — the script prints a per-model coverage list so this is never hidden.

**PRICE FLUCTUATION (2026-10-25):** the ledger stores the ACTUAL dollars paid per
conversation, so its **DOLLAR AVERAGES blend price eras** (a discounted day
averages with a full-price day) — that is SPEND, not a rate. A **prediction never
uses historic dollars**: the check re-prices each model's historic TOKENS with
**LIVE** endpoint prices, so a past discount cannot skew it. `--report` shows the
effective $/1M actually paid per provider and calls out a rate that VARIED, so a
price era is visible instead of averaged away.

**THE PROBE — A MEASURED COMPARISON (2026-10-24):** `node scripts/model-probe.js`
sends ONE FIXED, IDENTICAL request to every listed model (at its cheapest-priced
endpoint) and reads the REAL cost out of OpenRouter's own `usage` object, writes
a `taskType: "benchmark"` ledger entry per model, and prints the measured
ranking. It is **CACHE-AWARE BY DEFAULT** (a warm call with the same context,
then a measured call) because this app's cost is dominated by cache reads, so a
single cold call would measure `cache=0` and miss the biggest term; `--single`
reverts to one call. It is **FULLY AUTONOMOUS — the AI runs it; the user does nothing**. The
benchmark rows are EXCLUDED from the real-work averages and instead serve as a
model's cold-start proxy. **WHEN THE USER ASKS "find me the cheapest model", the
AI runs BOTH the price check (`.kilo/tools/cheapest-model.ps1`, the RATE basis)
AND the probe (the MEASURED basis), then reports the winner under each** — and
recommends the model that wins on both, or explains why they split. It has a
**HARD COST CAP** (`--max-cost`, default $0.05) and prints its **TOTAL SPENT** —
determining the cheapest model costs a fraction of a cent (measured 2026-10-24:
$0.000809 for three models), never a conversation's worth; a rejected request
(e.g. a 404) is billed nothing. `--dry` plans the calls with no cost.

**THE RUN ORDER + THE DECISION RULE (2026-10-31 — so every session answers the
same).** When the user asks "find me the cheapest model", run the PROBE **first**
(then the price check), so the check's RECOMMENDATION line sees the fresh
measured rows. **An UNUSED model is fully eligible**: it can win the MEASURED
basis (the probe measures every listed model, used or not) and the RATE basis
(a pure rate comparison); only the REAL-HISTORY basis excludes it, because it
has no data.

**THE PROBE MUST USE THE CHEAPEST ENDPOINT FROM THE PRICE CHECK.** The probe
queries `cheapest-model.ps1 --models "model"` to get the cheapest endpoint for
each model, then runs the benchmark there. The probe's own endpoint selection
(by prompt price only) is DEPRECATED — it was buggy (picked Relace/fp4 over
cheaper Baidu/fp8 for v4-flash-0731).

**DECISION HIERARCHY (highest to lowest confidence):**

1. **RATE + REAL-HISTORY CONSENSUS** — if the SAME-SIZE winner and the SAME-WORK
   winner (models with real history only) agree on model+endpoint, that is the
   pick. Real conversations + exhaustive rate comparison beat a micro-benchmark.

2. **RATE + REAL-HISTORY SPLIT, MEASURED AGREES WITH ONE** — if RATE and
   REAL-HISTORY disagree but MEASURED agrees with one, prefer the consensus
   between RATE/REAL-HISTORY and MEASURED. State the split.

3. **ALL THREE AGREE** — the pick is that model+endpoint.

4. **ALL THREE SPLIT** — report all three winners and ask the user.

5. **MEASURED-ONLY (never-used model)** — if the MEASURED winner is a model
   with NO ledger history, and RATE/REAL-HISTORY have no data for it, prefer
   MEASURED (real measurement beats modelled rate) and say it should be
   confirmed with one real conversation.

6. **PROBE FAILED** — fall back to the RATE winner and say the measurement was
   unavailable.

The config write uses this synthesised pick. **The winner is the SINGLE cheapest
endpoint across ALL listed models — not the cheapest per model, and not
"the cheapest endpoint of the Tier-A model". The user switches the whole
model selection to the winner.** The free Kilo Gateway (tier D) is NOT a
comparison candidate: it is a deliberate zero-cost choice the user makes on
purpose, so the script never reports it as "the cheapest". **The script casts
every price with `[double]` before the arithmetic: OpenRouter returns prices
as STRINGS, and a raw `"0.00000001208" * 1e6` is string REPETITION in
PowerShell (a 15-million-character line), not multiplication.** Never multiply
an OpenRouter price without the cast.

**THE LEDGER IS CLEARED ONLY WHEN THE USER EXPLICITLY ASKS** (2026-10-23):
`node scripts/token-tracker.js --clear` refuses without `--confirm`, and the
AI must NEVER clear it on its own initiative — not for size, not for
"freshness", not as part of another task. Only the user's explicit words
("clear the token tracking", "start the token tracking fresh", etc.)
authorize a wipe.

**THE LEDGER IS A COST & CONVERSATION TRACKER, NOT TOKENS ONLY (2026-10-24).**
Each entry also carries the MODEL (display name + OpenRouter id), the provider
endpoint slug used, the reasoning effort, the agent STEPS, the token breakdown
(input / cache-read / cache-write / output / reasoning), the cache-hit rate,
the task label, the outcome, and the PRICE paid in dollars. The point is the
long-term view: a more intelligent model may finish the same work with fewer
tokens/steps, so a slightly more expensive rate card can still be the cheaper
conversation. `node scripts/token-tracker.js --report` prints the per-model
averages (avg tokens, avg steps, avg cost per conversation) so the comparison
uses REAL behaviour, never a guess. When the user asks "what's the cheapest
model", the answer is CALCULATED from these numbers plus the live endpoint
prices — never estimated. At the end of every conversation the AI asks the
user for the tokens AND the price (and auto-detects the model from
`.kilo/kilo.jsonc` when it can).

**ENDPOINT SLUG FORMAT:** the script output shows provider and quantization in
separate columns (e.g., `StreamLake | z-ai/glm-5.3-flash-20260826 [fp8]`). The
OpenRouter endpoint slug is the provider name (lowercase, spaces removed) +
`/` + quantization (e.g., `streamlake/fp8`, `open-inference/fp4`, `relace`,
`deepinfra`, `together`). ALWAYS combine them — never use just the provider name.

Then:
- The **default** choice is the SINGLE cheapest ENDPOINT across all listed
  models (by the cost of the simulated request — the ledger's real token mix).
  When the winner changed, the config write covers BOTH the `model` line AND
  the endpoint pin (§2 steps 2–3): if the winning model is not the current
  one, the `"model"` key changes too, not just `options.provider.only`. The
  free Kilo Gateway (tier D) is never chosen by the check — it is a
  deliberate zero-cost choice the user makes on purpose.
- If the winner changed, follow §2 steps 2–3 (write the config, one line to the
  user).
- Fold the result into the single start-of-conversation confirmation sentence
  §0b already requires. Do NOT send a separate message for it.

**Escalate the model when the task demands it** (and say why in one clause):
Tier A/B is the default; use a stronger model only when the task is a
large, high-risk refactor of the app's core (a rewrite of the notes pipeline,
the tracking format, or a contract-breaking change) — in that case name the
escalation in the same start-of-conversation sentence and keep the cheap model
for everything else. NEVER escalate on cost grounds alone, and NEVER
downgrade a task the user asked to be done carefully.

### 3.1 THE STOP GATE — ONLY AFTER AN EXPLICITLY-REQUESTED CHECK (2026-10-23)

The price check is not a report — it is a **GATE**, but ONLY when the user
explicitly requested it (§3's trigger phrases). When the user asked, the
sequence is exactly:

1. Run the price check (ONE command, §3).
2. Write the winning model+provider into `.kilo/kilo.jsonc` (only if it
   changed — §3's "only rewrite the file when the winner changed").
3. In the **first visible response**, state the model + the endpoint it is
   pinned to + the $/1M input/output prices, and say: **"pick it in the model
   picker (Ctrl+P → Models, or /models) to use it now."** The picker is
   USER-interactive: the AI can never claim it switched the model.
4. **STOP. WAIT for the user to confirm the selection.** The AI may NOT begin
   the work (reads, searches, the plan, any edit) before that confirmation —
   the point is that the work must not run on the wrong (more expensive)
   model while the user is still switching.

**IF THE USER SAYS "continue without switching"** (they are trying a model
that is not on the list — the user does this deliberately): **CONTINUE ON THE
CURRENT MODEL.** The AI obeys immediately and does NOT: add that model to the
list in §1, re-tier / reorder / remove a row, or widen the price check's
universe. An unlisted model is honored for that conversation only (§1: "mention
it once and ASK — never write it in").

**NO CHECK REQUESTED = NO STOP AND NO MODEL STATEMENT.** When the user did
not ask for the cheapest-model check, the AI does NOT run it, does NOT write
`.kilo/kilo.jsonc`, does NOT name a model, and does NOT stop — it gives the §0b
cost & quality confirmation and proceeds with the user's request. "A first
response that does not name the model is a rule violation" is REMOVED
(2026-10-23): the mandatory part is the confirmation sentence itself, which is
always stated regardless of the check.

---

## 4. Checking model capabilities (modality/architecture)

When the user asks for a model with specific capabilities (e.g., "vision model", "image input", "video input"), the agent MUST:

1. **Check the model's `architecture.modality` field** via the OpenRouter models API (`GET /api/v1/models`) — this field declares the input/output modalities (e.g., `text→text`, `text+image→text`, `text+image+video→text`).
2. **Filter the price check to only models with the requested capability** — use the `--models` override to price only the capable models from the user's list (§1) or models the user explicitly names.
3. **Report capability status** in the price check output so the user knows which models support what.

The OpenRouter models list endpoint returns `architecture.modality` for every model. Example query:

```powershell
$resp = Invoke-RestMethod -Uri "https://openrouter.ai/api/v1/models" -Headers @{Authorization="Bearer $env:OPENROUTER_API_KEY"}
$resp.data | Select-Object id, name, @{Name='Modality';Expression={$_.architecture.modality}}
```

**GLM 5.3 Flash note (2026-10-24):** The model declares `text+image+video→text` modality (vision + video capable), but its OpenRouter endpoint currently returns **no pricing data** — the price check cannot evaluate it until pricing is published.

---

## 5. Resolving a model name that is not in the list

Use the models.dev catalog (`https://models.dev/api.json`) to map a bare model
name to its provider, and the OpenRouter endpoints API for live pricing:

```powershell
$j=Get-Content -Raw "$env:TEMP\models-dev-api.json" | ConvertFrom-Json   # catalog snapshot
$r=Invoke-RestMethod -Uri "https://openrouter.ai/api/v1/models/<author>/<slug>/endpoints" -Headers @{Authorization="Bearer $env:OPENROUTER_API_KEY"}
```

Refresh the catalog snapshot with
`Invoke-WebRequest -Uri "https://models.dev/api.json" -OutFile "$env:TEMP\models-dev-api.json"`
when a model is not in the local copy.

---

## 6. Cost transparency (the user checks this)

The user reads the cost of every task. When a model/provider change is made,
state the numbers in plain English: the endpoint, the $/1M input and $/1M output
price, and — where it differs from the default — what it costs more or less
per request. A model switch that is not cheaper than the default is not made
without the user asking for it.

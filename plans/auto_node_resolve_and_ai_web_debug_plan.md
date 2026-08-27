# Plan: Auto custom-node resolution + AI real-time web debugging

## 1. Problem (from `dist/dashboard.log`)

Recurring "custom node not installed" generation failures across many sessions:

- `20:34` — `Node 'Patch Sage Attention KJ' not found` (KJNodes pack)
- `21:21` — `Node 'Text Multiline' not found` (WAS pack)
- `21:49` / `21:53` — pre-flight caught `['JWFloatDiv']` missing but only REPORTED it; the pack was never installed, so generation stayed blocked.

### Root cause A — a real bug
[`_fetch_manager_registry()`](backend/custom_node_registry.py:168) appends to `class_cache`, but the local variable is `class_index` (declared at line 143). `class_cache` is undefined in that scope → `NameError` → swallowed by the broad `except` at line 172 → the class-type reverse index is **silently empty**. `resolve_class_nodes()` (which maps `JWFloatDiv` → `comfyui-various` git URL) can therefore never work.

### Root cause B — missing wiring
`resolve_class_nodes()` is **never called**. Recipe augmentation ([`recipes_list`](backend/main.py:1380) / [`recipes_detail`](backend/main.py:1430)) only resolves the recipe's *incomplete* `custom_nodes` list. A node like `JWFloatDiv` is in the graph but not in that list, so its pack is never installed. The generate-time pre-flight ([`main.py:400`](backend/main.py:400)) only *detects* the missing class — it cannot fix it because the pod is already launched.

### Root cause C — AI has no internet
The assistant only sees the snapshot (pod state, last error, logs, recipe library) and can only propose `app-actions` for approval. It cannot look up "which pack provides JWFloatDiv" or "how to install it."

## 2. Part 1 — Fix the core issue (auto-get all nodes/settings)

### 2.1 Fix the class_cache/class_index bug
In `backend/custom_node_registry.py` `_fetch_manager_registry()`:
- Rename the local `class_index` (line 143) to `class_cache` so the append at line 168 targets the right variable.
- Keep the `global _manager_cache, _class_cache` declaration.
- The `except` at line 172 must log the actual exception (currently it swallows silently) so future failures are diagnosable.

### 2.2 Wire class-type resolution into recipe augmentation
In `backend/main.py` `recipes_list` and `recipes_detail`:
- After `resolve_custom_nodes(recipe.custom_nodes)`, also call `resolve_class_nodes(graph_class_types)` where `graph_class_types` = the set of `class_type` values in the recipe's `workflow_graph`, minus built-in ComfyUI nodes.
- Merge the two URL lists, dedupe, and set `custom_node_urls` to the union.
- `custom_node_missing` = packs that still have no URL (from both sources).
- This means clicking "Use" on a recipe now pre-fills the nodes box with EVERY pack the graph needs — including `comfyui-various` for `JWFloatDiv`.

### 2.3 Make the generate-time pre-flight actionable
In `backend/main.py` `generate()`:
- When `_probe_custom_nodes_ready()` returns missing class_types, call `resolve_class_nodes(missing)` to get the pack git URLs.
- Include the exact pack name/URL to add in the 409 error detail, e.g. "ComfyUI is missing node 'JWFloatDiv' — install pack https://github.com/jamesWalker55/comfyui-various (or add it to the Custom Nodes box and relaunch)."
- This turns a dead-end error into a fixable instruction.

## 3. Fix 2 — Give the AI real-time internet debugging

### 3.1 New `backend/web_search.py` (read-only)
- `web_search(query, max_results=5)`:
  - If `BRAVE_API_KEY` or `SERPER_API_KEY` is set in `.env`, use that API (Brave `/v1/web/search` or Serper `/v1/search`).
  - Else fall back to DuckDuckGo HTML (`https://html.duckduckgo.com/html/?q=...`), parse result links/titles/snippets.
  - Returns a plain-text list of `title — url — snippet`.
- `fetch_url(url, max_chars=4000)`:
  - GET the URL (timeout, follow redirects), strip HTML tags/scripts/styles, return the first `max_chars` of visible text.
  - Cap response size; never follow into binary content.
- Both are strictly read-only. No secrets logged. Errors return a short message, never crash.

### 3.2 Automatic read-only tool loop in `chat_stream()` / `chat()`
- Add a fenced block the AI can emit: ```` ```web-tool {"search": "query"} ``` ```` or ```` ```web-tool {"fetch": "https://..."} ``` ````.
- In the chat loop, after the model replies:
  - If a `web-tool` block is present, execute it server-side (NO approval — read-only), append the results as a `user` message ("Web search results for 'query': ..."), and re-call the model.
  - Cap iterations (e.g. 3 tool calls per turn) to bound cost/latency.
  - The final reply (with any `app-actions`) is what reaches the user.
- **State-changing actions still require approval** — only read-only lookups are automatic. `app-actions` blocks are unchanged and still gated by the user.

### 3.3 System prompt / ACTION_INSTRUCTIONS update
- Tell the AI it MAY use `web-tool` for read-only lookups (e.g. "which pack provides node X", "how to install Y") automatically.
- Reiterate: `web-tool` is read-only; any change to the app (launch pod, edit knowledge, add model, etc.) must still be an `app-actions` proposal awaiting approval.

## 4. Docs, rebuild, handoff

- Update `backend/assistant_knowledge.md` with: the class-type auto-resolution fix, the `web-tool` capability, and the read-only/approval boundary.
- Rebuild the exe via `scripts/build_exe.bat` (standing rule — the user runs the packaged exe).
- Update `HANDOFF.md` (completed work, pending verification steps, new verified facts) and commit/push.

## 5. Verification (short, for the user)
- Step → Launch the exe, click "Use" on the Krea-2 recipe.
- Expected → The Custom Nodes box is pre-filled with ALL packs the graph needs (including the one providing `JWFloatDiv`); no "missing pack" warning.
- Failure → A pack is still missing; check `dist/dashboard.log` for the `[NodeRegistry]` class-resolution lines.
- Step → Start the pod, generate.
- Expected → Generation succeeds (no "Node 'X' not found").
- Failure → The error now names the exact pack to add; the AI can `web-tool` search for it and propose the fix.
- Step → In the assistant, ask "which pack provides JWFloatDiv".
- Expected → The AI searches the web automatically (read-only) and answers; no approval needed for the search.
- Failure → The AI says it cannot search; check the log for the `[WebSearch]` lines.
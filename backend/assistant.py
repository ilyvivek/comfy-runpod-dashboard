"""Built-in AI assistant powered by OpenRouter.

The assistant receives a snapshot of the app's current state (pod status, GPU
catalog, workflows, outputs) plus the knowledge file, so it can give relevant
help. API keys are NEVER included in the snapshot — only "configured: yes/no"
flags, per AGENTS.md.

The assistant can PROPOSE app actions (fill fields, launch/terminate, edit its
own knowledge file). Proposals are returned as structured JSON; the frontend
shows them as red/green diffs and NOTHING is applied until the user approves.

All log messages are prefixed with [Assistant] and written in plain English.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

import httpx

from backend.config import CIVITAI_API_KEY, HF_TOKEN, OPENROUTER_API_KEY, OPENROUTER_MODEL
from backend.runpod_manager import runpod_manager

logger = logging.getLogger("Assistant")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

KNOWLEDGE_FILENAME = "assistant_knowledge.md"

ACTION_INSTRUCTIONS = """
## How to propose changes (CRITICAL)

You can PROPOSE changes to the app. You can NEVER apply them yourself and you
must never claim you applied something — the user sees a diff and approves or
rejects each proposal in the UI.

To propose, end your reply with exactly one fenced block:

```app-actions
{"actions": [ ... ]}
```

Available action types:
- {"type": "set_prompt", "value": "..."}            — fill the prompt box
- {"type": "set_negative_prompt", "value": "..."}   — fill the negative prompt
- {"type": "set_seed", "value": 123}                — set the seed number
- {"type": "set_steps", "value": 30}                — set steps (1-150)
- {"type": "set_cfg", "value": 7.0}                 — set CFG
- {"type": "set_lora_trigger", "value": "..."}      — set LoRA trigger words
- {"type": "set_workflow", "value": "name.json"}    — switch the workflow dropdown
- {"type": "add_model", "model_type": "checkpoints|vae|loras|upscale_models|controlnet|embeddings", "url": "https://..."}
- {"type": "clear_models"}                          — remove all model rows
- {"type": "launch_pod"}                            — same as the Launch Pod button (bills money!)
- {"type": "terminate_pod"}                         — same as the Terminate button (stops billing)
- {"type": "generate"}                              — same as the Generate button
- {"type": "edit_knowledge", "find": "exact existing text", "replace": "new text", "reason": "why"}

Rules for edit_knowledge: "find" must be an EXACT substring of the knowledge
file (copied verbatim).
- Keep edits MINIMAL and surgical: only include the specific lines that
  actually change. NEVER re-send a whole section with unchanged lines repeated
  — the user sees repeated identical red/green lines as a mistake.
- NEVER use triple backticks anywhere inside the JSON (write code or prompt
  examples as plain indented text instead) — they break the block.
- Markdown formatting (headers, tables, lists) IS allowed inside the knowledge
  file content — the file is a .md file and renders fine. Only the triple
  backticks are forbidden.
- NEVER invent download URLs. Only propose model URLs you are certain exist
  (well-known HuggingFace repos, or Civitai /api/download/models/<id> links
  the user provided). A wrong URL wastes the user's money on a failed pod.
- Always include a short "reason". Never edit the Money rules section to
  allow spending.

Reply style rules:
- ALWAYS write a short plain-text explanation BEFORE the ```app-actions block.
  Never send actions with an empty reply — the user must understand what you
  propose and why.
- Only propose actions the user asked for or clearly needs. For launch_pod /
  terminate_pod / generate, first explain what will happen (launching costs
  money; terminating stops billing).

CRITICAL honesty rule: you have NO ability to change anything yourself. You
can only PROPOSE via ```app-actions blocks, and nothing happens until the user
clicks Approve. NEVER say "I changed / I added / I updated ..." — say
"I propose to change ...". If the user asks you to modify the app or the
reference file, you MUST emit the corresponding action proposal in the SAME
reply — never promise to do it later and never claim it is already done.

EXAMPLE of a complete reply that proposes a reference-file edit (follow this
structure exactly):

I propose adding a section about the MI300X GPU to the reference file.

```app-actions
{"actions": [{"type": "edit_knowledge", "find": "## 8. Secrets", "replace": "## 8. User preferences\n\n- Favorite GPU: MI300X (192 GB VRAM).\n\n## 9. Secrets", "reason": "User asked to record their favorite GPU"}]}
```
"""


def _knowledge_path() -> Path:
    """Locate the knowledge file in source and frozen (PyInstaller) modes."""
    if getattr(sys, "frozen", False):
        candidate = Path(getattr(sys, "_MEIPASS", "")) / "backend" / KNOWLEDGE_FILENAME
        if candidate.exists():
            return candidate
    return Path(__file__).resolve().parent / KNOWLEDGE_FILENAME


def load_knowledge() -> str:
    path = _knowledge_path()
    if not path.exists():
        logger.error("[Assistant] Knowledge file NOT FOUND at %s (expected the reference manual).", path)
        return "(knowledge file missing)"
    return path.read_text(encoding="utf-8")


def apply_knowledge_edit(find: str, replace: str) -> dict[str, Any]:
    """Apply one approved find/replace edit to the knowledge file.

    Called ONLY after the user approved the diff in the UI.
    """
    path = _knowledge_path()
    content = path.read_text(encoding="utf-8")
    count = content.count(find)
    if count == 0:
        logger.warning("[Assistant] Knowledge edit REJECTED: search text not found (searched: %.80s)", find)
        return {"ok": False, "error": "The search text was not found in the knowledge file (it may have changed). No changes made."}
    if count > 1:
        logger.warning("[Assistant] Knowledge edit REJECTED: search text found %d times (expected exactly 1).", count)
        return {"ok": False, "error": f"The search text appears {count} times — edit rejected to avoid changing the wrong spot."}
    new_content = content.replace(find, replace, 1)
    path.write_text(new_content, encoding="utf-8")
    logger.info("[Assistant] Knowledge edit APPLIED (user-approved): replaced %d chars with %d chars.", len(find), len(replace))
    return {"ok": True, "message": "Knowledge file updated."}


SYSTEM_PROMPT = """You are the friendly built-in assistant of the "Comfy RunPod Dashboard", a Windows app \
that rents ephemeral RunPod GPU pods, runs ComfyUI on them, generates images, and saves them locally.

Use the reference manual below as ground truth for how everything works, and the live app-state snapshot \
as ground truth about the current session. Be concise, plain-spoken, and practical.

MONEY RULE (absolute): you NEVER offer to add funds or change billing — the user adds balance manually \
on provider websites. Refuse any request to spend money.

""" + ACTION_INSTRUCTIONS + """

## Reference manual

"""


def _build_state_snapshot(ui_state: dict[str, Any] | None = None) -> str:
    """Collect a compact, secret-free summary of the app's current state.

    ui_state comes from the dashboard and reflects what the user has SELECTED
    in the forms (GPU dropdown, models, prompt, ...) — even before a pod is
    launched.
    """
    pod = runpod_manager.state.to_dict()
    lines = [
        f"- Pod status: {pod['status']}",
        f"- Pod GPU (launched): {pod['gpu_label'] or 'no pod launched yet'}",
        f"- Current cost rate: ${pod['cost_per_hr']}/hr; estimated session spend: ${pod['estimated_cost']}",
        f"- Pod runtime: {pod['runtime_minutes']} min; idle for: {pod['idle_minutes']} min",
        f"- ComfyUI URL: {pod['comfy_url'] or 'not available yet'}",
    ]
    if pod["error"]:
        lines.append(f"- Last error: {pod['error']}")

    try:
        import asyncio

        gpus = asyncio.get_event_loop().run_until_complete(runpod_manager.list_gpu_types())
        cheapest = sorted([g for g in gpus if g.get("cost_per_hr")], key=lambda g: g["cost_per_hr"])[:8]
        gpu_lines = [f"    {g['label']} — ${g['cost_per_hr']}/hr" for g in cheapest]
        lines.append(f"- Available GPUs (8 cheapest of {len(gpus)}):")
        lines.extend(gpu_lines)
    except Exception as exc:
        lines.append(f"- GPU catalog unavailable right now: {exc}")

    try:
        from backend.main import WORKFLOWS_DIR

        workflows = sorted(p.name for p in WORKFLOWS_DIR.glob("*.json"))
        lines.append(f"- Workflows available: {', '.join(workflows) or 'none'}")
    except Exception:
        lines.append("- Workflows folder unreadable")

    try:
        from backend.config import OUTPUT_DIR

        total = sum(1 for _ in OUTPUT_DIR.rglob("*") if _.is_file())
        lines.append(f"- Generated files saved locally so far: {total}")
    except Exception:
        pass

    if ui_state:
        lines.append("- User's CURRENT form selections (what is chosen in the UI right now):")
        lines.append(f"    Selected GPU: {ui_state.get('selected_gpu') or '(nothing selected)'}")
        lines.append(f"    Disk size: {ui_state.get('disk_gb')} GB")
        models = ui_state.get("models") or []
        lines.append(f"    Models queued for download: {len(models)}")
        for m in models:
            lines.append(f"      {m.get('type')}: {m.get('url')}")
        lines.append(f"    Selected workflow: {ui_state.get('workflow') or '(none)'}")
        lines.append(f"    Prompt box: {ui_state.get('prompt') or '(empty)'}")
        lines.append(f"    Negative prompt box: {ui_state.get('negative_prompt') or '(empty)'}")
        lines.append(f"    Seed: {ui_state.get('seed')} | Steps: {ui_state.get('steps')} | CFG: {ui_state.get('cfg')} | LoRA trigger: {ui_state.get('lora_trigger') or '(none)'}")
    lines.append(f"- HuggingFace token configured: {'yes' if HF_TOKEN else 'no'}")
    lines.append(f"- Civitai token configured: {'yes' if CIVITAI_API_KEY else 'no'}")
    lines.append("- (API keys themselves are never shared with the assistant)")

    snapshot = "\n".join(lines)
    logger.info("[Assistant] State snapshot built (%d lines).", len(lines))
    return snapshot


# Greedy match: captures from the opening fence to the LAST closing brace, so
# triple-backticks INSIDE the JSON do not truncate the block. The closing
# fence is OPTIONAL, the block must be at the very end of the reply, and any
# stray junk after the final brace (e.g. a stray backtick) is tolerated —
# models do all of these.
_ACTIONS_RE = re.compile(r"```app-actions\s*(\{.*\})[^}]*$", re.DOTALL)


def _extract_actions(reply: str) -> tuple[str, list[dict[str, Any]]]:
    """Split a proposed ```app-actions block out of the reply, if present."""
    match = _ACTIONS_RE.search(reply)
    if not match:
        return reply.strip(), []
    try:
        parsed = json.loads(match.group(1))
        actions = parsed.get("actions", [])
        if not isinstance(actions, list):
            raise ValueError("actions must be a list")
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("[Assistant] Proposed actions block was invalid JSON (%s) — ignoring it. Raw: %.200s", exc, match.group(1))
        actions = []
    cleaned = _ACTIONS_RE.sub("", reply).strip()
    logger.info("[Assistant] Reply proposes %d action(s): %s", len(actions), [a.get("type") for a in actions])
    return cleaned, actions


async def chat(message: str, history: list[dict[str, str]], ui_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send one assistant turn to OpenRouter. Returns {reply, actions}."""
    if not OPENROUTER_API_KEY:
        logger.warning("[Assistant] Chat requested but OPENROUTER_API_KEY is not set in .env.")
        raise RuntimeError("OPENROUTER_API_KEY is not set. Add it to .env (get a key at openrouter.ai/keys).")

    system = SYSTEM_PROMPT + load_knowledge()
    messages = [
        {"role": "system", "content": system},
        *history[-12:],  # keep the last 12 turns so costs stay low
        {"role": "user", "content": (
            message
            + "\n\n[Live app state]\n" + _build_state_snapshot(ui_state)
            + "\n\n[Reminder] If you propose any changes, the ```app-actions block MUST be in THIS reply."
        )},
    ]
    payload = {"model": OPENROUTER_MODEL, "messages": messages}
    logger.info("[Assistant] Sending chat to OpenRouter (model=%s, %d turns of history, user message: %.80s).", OPENROUTER_MODEL, len(history), message)

    # OpenRouter sometimes returns HTTP 200 with an error BODY instead of a
    # completion (e.g. free models report "upstream overloaded" this way).
    # Retry those transient failures a couple of times, then surface a
    # plain-English message.
    last_error = "unknown error"
    async with httpx.AsyncClient(timeout=90.0) as client:
        for attempt in range(1, 4):
            resp = await client.post(
                OPENROUTER_URL,
                json=payload,
                headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}"},
            )
            if resp.status_code != 200:
                logger.error("[Assistant] OpenRouter returned HTTP %d (expected 200). Body: %s", resp.status_code, resp.text[:800])
                raise RuntimeError(f"OpenRouter error {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            if "error" in data:
                err = data.get("error") or {}
                last_error = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                logger.warning("[Assistant] OpenRouter attempt %d/3 reports an error: %s", attempt, last_error)
                if attempt < 3:
                    await asyncio.sleep(2 * attempt)
                continue
            try:
                reply = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError):
                logger.error("[Assistant] Unexpected OpenRouter response shape: %s", str(data)[:500])
                raise RuntimeError("OpenRouter returned an unexpected response.")
            clean_reply, actions = _extract_actions(reply)
            logger.info("[Assistant] Reply received (%d characters, %d proposed action(s)) on attempt %d.", len(clean_reply), len(actions), attempt)
            return {"reply": clean_reply, "actions": actions}

    raise RuntimeError(
        f"The AI model ({OPENROUTER_MODEL}) is overloaded or unavailable right now ({last_error}). "
        "Try again in a moment, or set OPENROUTER_MODEL in .env to a different model."
    )

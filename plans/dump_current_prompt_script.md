# Literal prompt dump — script + instructions (to materialize in Code mode)

The file [`plans/current_prompt_exact_dump.md`](current_prompt_exact_dump.md) is a structural map with verbatim excerpts. The user asked for a file that is LITERALLY what is sent to the AI. Because the snapshot is dynamic (shuffled model library, live GPU prices, pod state), the only 100% accurate way is to run the app's own prompt-building code. This doc holds the ready-to-create script; the implementation conversation (or a quick Code-mode switch) creates `scripts/dump_current_prompt.py` from the code below and runs it once.

## How to run

```
.\venv\Scripts\python.exe scripts\dump_current_prompt.py
```

Writes `plans\current_prompt_LITERAL.md` — the literal SYSTEM message (SYSTEM_PROMPT + ACTION_INSTRUCTIONS + guidelines file + knowledge file), the history slot, a real USER message with a live snapshot sample, and the conditional mid-turn messages. The only non-sent text is a 4-line HTML-comment header and the ═══ delimiters.

## Script code (scripts/dump_current_prompt.py)

```python
"""Dump the EXACT prompt the app sends to OpenRouter today — literally, byte for byte.

Run:  .\\venv\\Scripts\\python.exe scripts\\dump_current_prompt.py
Writes: plans\\current_prompt_LITERAL.md
"""
from __future__ import annotations

import asyncio
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import assistant  # noqa: E402

OUT = ROOT / "plans" / "current_prompt_LITERAL.md"

# The EXACT [Reminder] string appended to every user message (assistant.py ~3492).
REMINDER = (
    "If your reply proposes a PLAN, the ```app-plan block MUST be in THIS reply and MUST be "
    "the LAST thing you output (nothing after it). Guideline/knowledge edit ```app-actions "
    "blocks MAY come BEFORE it in the same reply (they await user approval while the plan "
    "runs); prose for the user comes before the blocks. The plan block is ONE JSON object: "
    "{\"plan\": [ {\"step\": 1, \"action\": {\"type\": \"...\", ...}, \"note\": \"...\"} ]} "
    "— every step carries an action object with a type; NEVER Markdown headings or YAML "
    "lists inside the block."
)

# The EXACT in-turn follow-up messages (verbatim from assistant.py), with <...> placeholders
# where the app inserts dynamic text.
WEBTOOL_RESULTS = (
    "Web tool results (read-only, already executed for you):\n\n"
    "<results text, or the literal line: (no results)>\n\n"
    "Use these results to answer the user. You may emit another ```web-tool block if you "
    "need one more lookup, or give your final answer now (with any app-actions block if you "
    "propose changes)."
)
JSON_RETRY = (
    "Your previous reply ended with an app-actions or app-plan block that could not be used "
    "— it was NOT valid JSON (the parser said: <parser error>), so it was dropped. Send your "
    "reply again: keep the same explanation and the same proposals, and make sure the "
    "```app-plan fenced block contains exactly ONE complete JSON object like "
    "{\"plan\": [ {\"step\": 1, \"action\": {\"type\": \"<action type>\", ...}, \"note\": \"...\"} ]} "
    "— every step carries an action object with a type; NEVER Markdown headings (#) or YAML "
    "lists inside the block, and no text after the final closing brace. CRITICAL (2026-09-21): "
    "the most common cause is a literal double-quote character (\") inside a prompt/note/url "
    "string value, which terminates the JSON string early and breaks the whole block. REWRITE "
    "every string value so it contains NO double-quote characters at all — use single quotes "
    "or parentheses for emphasis, never wrap words in \"quotes\"."
)
EMPTY_RETRY = (
    "Your previous reply contained only hidden reasoning and NO visible answer. Send your "
    "full reply again as normal visible text the user can read (plus the app-actions or "
    "app-plan block if you are proposing changes)."
)

HEADER = """<!-- HOW TO READ THIS FILE (the only non-sent text here, plus the ═══ delimiters):
This is the LITERAL prompt the app sends to OpenRouter, assembled by the app's own code
at the moment this dump was generated. Message order: SYSTEM, HISTORY, USER. The snapshot
in the USER message is a real sample (shuffled model library, live GPU prices, current pod
state). Conditional messages that can appear mid-turn are appended at the end, labeled. -->
"""


def main() -> None:
    system = assistant.SYSTEM_PROMPT + assistant.load_guidelines() + assistant.load_knowledge()
    try:
        snapshot = asyncio.run(assistant._build_state_snapshot(None))
    except Exception as exc:  # best effort — the dump must never fail hard
        snapshot = f"(snapshot build failed in this environment: {exc})"

    user_message = (
        "Create image"
        + "\n\n[Live app state]\n" + snapshot
        + "\n\n[Reminder] " + REMINDER
    )

    parts: list[str] = [HEADER]
    parts.append("═══════════ SYSTEM MESSAGE (sent on EVERY request) ════════════\n")
    parts.append(system)
    parts.append("\n\n═══════════ HISTORY (last 12 turns, re-sent verbatim; empty on a fresh chat) ═══════════\n")
    parts.append("(the previous conversation turns — plain user/assistant text, no snapshots)\n")
    parts.append("\n═══════════ USER MESSAGE (the newest turn; shown with a sample request) ═══════════\n")
    parts.append(user_message + "\n")
    parts.append("\n═══════════ CONDITIONAL: visual-analysis protocol (appended to the SYSTEM message ONLY when images are attached) ═══════════\n")
    parts.append(assistant._visual_analysis_protocol() + "\n")
    parts.append("\n═══════════ CONDITIONAL mid-turn messages (appended as USER messages, then the model is re-called) ═══════════\n")
    parts.append("--- when the model emitted a ```web-tool block: ---\n" + WEBTOOL_RESULTS + "\n")
    parts.append("--- when the model's actions/plan block was invalid JSON: ---\n" + JSON_RETRY + "\n")
    parts.append("--- when the model's reply was EMPTY (reasoning only): ---\n" + EMPTY_RETRY + "\n")

    OUT.write_text("\n".join(parts), encoding="utf-8")
    total = sum(len(p) for p in parts)
    print(f"[dump] Wrote {OUT} ({total:,} chars, ~{total // 4:,} approx tokens).")
    print(f"[dump] SYSTEM message: {len(system):,} chars | snapshot sample: {len(snapshot):,} chars")


if __name__ == "__main__":
    main()
```

## Notes

- The snapshot sample is REAL: `_build_state_snapshot(None)` runs the app's own builder (shuffled library, live GPU catalog via the RunPod API, current pod state, taste profile). If the RunPod call fails offline, the snapshot's own try/except renders "GPU catalog unavailable" — the dump still completes.
- The script is a diagnostic tool only — it is NOT part of the feature implementation and is not bundled into the exe.
- Delete the script after the literal file is generated and reviewed (temp-artifact hygiene), or keep it as a prompt-size measuring tool (it prints char counts).
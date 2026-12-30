"""Unified memory-edit layer (user mandate 2026-09-25).

ONE action type — ``edit`` — replaces the six legacy edit actions
(edit_knowledge, edit_guidelines, edit_recipe_notes, edit_model_notes,
update_visual_taste, edit_workflow). The AI may only ever edit text it was
SHOWN: every target below is rendered into the assistant's prompt/snapshot, and
``find`` must be copied VERBATIM from that text. The app REJECTS any edit whose
target is unknown or whose ``find`` is not present verbatim in the shown text —
so the AI can never edit something it cannot see.

Targets
-------
  guidelines        -> assistant_guidelines.md          (text find/replace)
  knowledge         -> assistant_knowledge.md           (text find/replace)
  taste_profile     -> visual_taste.json profile        (a ``key: value`` line)
  model:<filename>  -> recipe_library.json knowledge    (a ``field: value``
                       segment copied from the model's knowledge line in the
                       snapshot's BUILDING BLOCKS)

The optional ``round`` field (taste_profile only) records one calibration round
(prediction vs the user's verdict) — a mechanical data record, not a text edit.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

logger = logging.getLogger(__name__)

# label shown in the snapshot -> library field name
_KNOWLEDGE_LABELS: list[tuple[str, str]] = [
    ("purpose", "purpose"),
    ("author says", "civitai_summary"),
    ("base", "base_model"),
    ("trigger words", "trigger_words"),
    ("use when", "use_when"),
    ("recommended strength", "recommended_strength"),
    ("strengths", "strengths"),
    ("weaknesses", "weaknesses"),
    ("works with", "works_with"),
    ("conflicts", "conflicts_with"),
    ("comparisons", "comparisons"),
]
_LABEL_TO_FIELD = {label: field for label, field in _KNOWLEDGE_LABELS}
_LIST_FIELDS = {"trigger_words", "works_with", "conflicts_with"}
_SEMICOLON_FIELDS = {"conflicts_with"}

# The canonical UNKNOWN block (two lines: the editable field line + guidance).
UNKNOWN_KNOWLEDGE_LINE = (
    "      purpose: UNKNOWN\n"
    "      (look it up ROUTED BY URL TYPE: civitai.com link -> {\"model_info\": \"<filename>\"}; "
    "HuggingFace/other link -> model_info CANNOT help, fetch the Civitai JSON search instead "
    "(knowledge section 13.5). Or design an isolation test, or ask the user after the run; do NOT guess silently)"
)

VALID_TARGETS_HINT = "guidelines, nano_banana_guidelines, knowledge, taste_profile, prompt_template, system_rules, model:<filename>, open_questions"


def render_model_knowledge_line(entry: dict[str, Any]) -> str:
    """Render ONE model's knowledge EXACTLY as the snapshot shows it.

    This is the canonical, editable text: the AI copies a ``field: value``
    segment from it as ``find``. Returns the UNKNOWN block when the record is
    empty. The snapshot builder calls this so the shown text and the apply-time
    text can never diverge.
    """
    purpose = str(entry.get("purpose") or "").strip()
    summary = str(entry.get("civitai_summary") or "").strip()
    trigger = entry.get("trigger_words") or []
    base = str(entry.get("base_model") or "").strip()
    if not (purpose or summary or trigger or base):
        return UNKNOWN_KNOWLEDGE_LINE
    bits: list[str] = []
    if purpose:
        bits.append(f"purpose: {purpose}")
    elif summary:
        bits.append(f"author says: {summary}")
    if base:
        bits.append(f"base: {base}")
    if trigger:
        bits.append(f"trigger words: {', '.join(str(t) for t in trigger)}")
    if entry.get("use_when"):
        bits.append(f"use when: {entry['use_when']}")
    if entry.get("recommended_strength") is not None:
        bits.append(f"recommended strength: {entry['recommended_strength']}")
    if entry.get("strengths"):
        bits.append(f"strengths: {entry['strengths']}")
    if entry.get("weaknesses"):
        bits.append(f"weaknesses: {entry['weaknesses']}")
    if entry.get("works_with"):
        bits.append(f"works with: {', '.join(str(w) for w in entry['works_with'])}")
    if entry.get("conflicts_with"):
        bits.append(f"conflicts: {'; '.join(str(c) for c in entry['conflicts_with'])}")
    if entry.get("comparisons"):
        bits.append(f"comparisons: {entry['comparisons']}")
    if entry.get("confidence"):
        bits.append(f"[{entry['confidence']}]")
    return "      " + " | ".join(bits)


def parse_model_knowledge_line(line: str) -> dict[str, Any]:
    """Parse a canonical model-knowledge line back into a field dict.

    Splits on `` | `` and maps each ``label: value`` segment to its library
    field. List fields split on ``;`` (conflicts) or ``,`` (others);
    recommended_strength becomes a float when possible. Unknown labels and the
    guidance parenthetical are ignored.
    """
    out: dict[str, Any] = {}
    # LINE-AWARE: the UNKNOWN block is two lines (the field line + a guidance
    # parenthetical). Parse each line separately so the guidance line (no known
    # label) is ignored and never leaks into a field value.
    for raw_line in str(line or "").split("\n"):
        for seg in raw_line.split(" | "):
            seg = seg.strip()
            if not seg:
                continue
            if seg.startswith("[") and seg.endswith("]"):
                out["confidence"] = seg[1:-1].strip()
                continue
            if ": " not in seg:
                continue
            label, value = seg.split(": ", 1)
            field = _LABEL_TO_FIELD.get(label.strip())
            if not field:
                continue
            value = value.strip()
            if field in _LIST_FIELDS:
                sep = ";" if field in _SEMICOLON_FIELDS else ","
                out[field] = [p.strip() for p in value.split(sep) if p.strip()]
            elif field == "recommended_strength":
                try:
                    out[field] = float(value)
                except ValueError:
                    out[field] = value
            else:
                out[field] = value
    return out


_APPENDABLE_KNOWLEDGE_FIELDS = ("purpose", "use_when", "strengths", "weaknesses", "comparisons")


def _apply_model_knowledge(
    filename: str,
    find: str,
    replace: str,
    field: str = "",
    append: str = "",
    op: str = "",
) -> dict[str, Any]:
    """Apply ONE edit to a model's canonical knowledge line.

    THREE forms:
      1. STRUCTURED APPEND (session 223, 2026-09-30): ``append`` carries the new
         text and ``field`` names the writable knowledge field (default
         ``comparisons``). NO find/replace, NO anchoring, NO labels to invent —
         this removes the entire failure class where the AI anchored `find` on
         the head line or the read-only author-says segment (sessions 197, 216,
         222 and 2026-09-30 19:41).
      2. FIND/REPLACE: the classic verbatim find/replace on the rendered line
         (for MODIFYING existing text).
      3. SUPERSEDE (2026-11-28): ``op`` "supersede" retires ONE exact segment
         already in a field (``find``) and puts ``replace`` in its place (empty
         removes it) — so a field never stacks two contradictory statements. The
         retired text is archived, never destroyed.
    """
    from backend.recipe_library import load_library, set_model_knowledge_field

    filename = str(filename or "").strip()
    if str(op or "").strip().lower() == "supersede":
        return _supersede_model_knowledge(filename, field, find, replace)
    append = str(append or "").strip()
    if append:
        field = str(field or "").strip() or "comparisons"
        # ALIAS (2026-11-26, seen live: the AI wrote the display label "use when"
        # with a space, which the app rejected and the note was lost). Map any
        # snapshot label to its library field token before validating, so a
        # human-readable label can never silently fail the append.
        field = _LABEL_TO_FIELD.get(field, field)
        if field == "civitai_summary":
            return {"ok": False, "error": (
                "The `author says` field is the model author's own description and is READ-ONLY — "
                "it can never be appended to. Append to a writable field instead "
                f"(one of: {', '.join(_APPENDABLE_KNOWLEDGE_FIELDS)})."
            )}
        if field == "url":
            return {"ok": False, "error": "A model's url is not editable by any action — give the user the exact filename and the verified link in chat instead."}
        if field not in _APPENDABLE_KNOWLEDGE_FIELDS:
            return {"ok": False, "error": (
                f"Field '{field}' cannot be appended to. Writable append fields: "
                f"{', '.join(_APPENDABLE_KNOWLEDGE_FIELDS)}."
            )}
        if not filename:
            return {"ok": False, "error": "The model target needs a filename (target: model:<filename>)."}
        entry = (load_library().get("models") or {}).get(filename)
        if not isinstance(entry, dict):
            return {"ok": False, "error": f"Model '{filename}' is not in the library."}
        existing = str(entry.get(field) or "").strip()
        new_value = f"{existing} {append}".strip() if existing else append
        res = set_model_knowledge_field(filename, field, new_value)
        if res.get("ok"):
            logger.info("[MemoryEdit] Model knowledge APPEND on '%s' applied: %s", filename, field)
            return {"ok": True, "message": f"Model knowledge updated (appended to {field}).", "applied": [field]}
        return res
    if not filename:
        return {"ok": False, "error": "The model target needs a filename (target: model:<filename>)."}
    entry = (load_library().get("models") or {}).get(filename)
    if not isinstance(entry, dict):
        return {"ok": False, "error": f"Model '{filename}' is not in the library."}
    line = render_model_knowledge_line(entry)
    find = str(find or "")
    replace = str(replace or "")
    if not find:
        return {"ok": False, "error": "The find text is empty — copy a `field: value` segment VERBATIM from the model's knowledge line."}
    if find not in line:
        return {"ok": False, "error": (
            "The find text was not found VERBATIM in this model's knowledge line — copy it exactly as shown in the snapshot. "
            "Common cause: the model's FIRST line (filename | url | strength | loader info) is app plumbing and NOT editable — "
            "anchor `find` on a `label: value` segment of the knowledge line beneath it (purpose, author says, base, "
            "trigger words, use when, recommended strength, strengths, weaknesses, works with, conflicts, comparisons)."
        )}
    new_line = line.replace(find, replace, 1)
    before = parse_model_knowledge_line(line)
    after = parse_model_knowledge_line(new_line)
    applied: list[str] = []
    author_only = False
    for field, value in after.items():
        if before.get(field) == value:
            continue
        if field == "civitai_summary":
            # `author says` is the model author's own description — READ-ONLY.
            author_only = True
            continue
        res = set_model_knowledge_field(filename, field, value)
        if not res.get("ok"):
            return res
        applied.append(field)
    for field in before:
        if field not in after:
            if field == "civitai_summary":
                author_only = True
                continue
            res = set_model_knowledge_field(filename, field, "")
            if res.get("ok"):
                applied.append(f"cleared {field}")
    if not applied:
        if author_only:
            return {"ok": False, "error": (
                "The edit only changed the `author says` segment, which is the model author's own "
                "description and is READ-ONLY. To record a result, use the STRUCTURED APPEND form "
                "instead: an edit action with target model:<filename>, a `field` (comparisons, "
                "strengths, weaknesses, use when, or purpose) and an `append` text — NO find and NO "
                "replace. The app appends your text to that field."
            )}
        return {"ok": False, "error": (
            "The edit produced no change to the model's knowledge. The `replace` must keep a "
            "RECOGNIZED field label and change its value — valid labels: "
            + ", ".join(label for label, _ in _KNOWLEDGE_LABELS)
            + ". An invented label (e.g. USER-VERIFIED, NOTES) is dropped, so the line is unchanged."
        )}
    logger.info("[MemoryEdit] Model knowledge edit on '%s' applied: %s", filename, ", ".join(applied))
    return {"ok": True, "message": f"Model knowledge updated ({', '.join(applied)}).", "applied": applied}


def _supersede_model_knowledge(filename: str, field: str, old: str, new: str) -> dict[str, Any]:
    """Retire one segment of a model's knowledge field and archive it.

    Structured (op "supersede"): ``old`` is the exact segment being retired
    (copied verbatim from that field) and ``new`` is the text that takes its
    place (empty removes it). The retired text is appended to the entry's
    ``superseded`` archive so prior evidence is never destroyed, and the field is
    left holding ONE coherent statement instead of two contradictory ones.
    """
    from backend.recipe_library import load_library, save_library, set_model_knowledge_field

    if not filename:
        return {"ok": False, "error": "The model target needs a filename (target: model:<filename>)."}
    field = _LABEL_TO_FIELD.get(str(field or "").strip(), str(field or "").strip())
    if field not in _APPENDABLE_KNOWLEDGE_FIELDS:
        return {"ok": False, "error": (
            f"Field '{field}' cannot be superseded. Writable fields: "
            f"{', '.join(_APPENDABLE_KNOWLEDGE_FIELDS)}."
        )}
    old = str(old or "")
    new = str(new or "")
    if not old.strip():
        return {"ok": False, "error": "A supersede needs the `old` text — the exact segment to retire, copied verbatim from that field."}
    entry = (load_library().get("models") or {}).get(filename)
    if not isinstance(entry, dict):
        return {"ok": False, "error": f"Model '{filename}' is not in the library."}
    existing = str(entry.get(field) or "")
    if old not in existing:
        return {"ok": False, "error": (
            f"The `old` text was not found in this model's '{field}' field — copy it exactly as shown in the knowledge line."
        )}
    new_value = re.sub(r"\s+", " ", existing.replace(old, new, 1)).strip()
    res = set_model_knowledge_field(filename, field, new_value)
    if not res.get("ok"):
        return res
    try:
        data = load_library()
        e = (data.get("models") or {}).get(filename)
        if isinstance(e, dict):
            hist = e.get("superseded")
            if not isinstance(hist, list):
                hist = []
            hist.append({"field": field, "text": old, "ts": time.time()})
            e["superseded"] = hist
            save_library(data)
    except Exception as exc:
        logger.warning("[MemoryEdit] Supersede applied but the retired text could not be archived: %s", exc)
    logger.info("[MemoryEdit] Model knowledge SUPERSEDE on '%s' applied: %s", filename, field)
    return {"ok": True, "message": f"Model knowledge updated (superseded text in {field}).", "applied": [field]}


def _apply_taste_profile(find: str, replace: str, round_obj: dict[str, Any] | None) -> dict[str, Any]:
    """Apply ONE line edit to the visual taste profile (+ optional round)."""
    from backend.visual_taste import apply_profile_updates, record_calibration_round

    replace = str(replace or "").strip()
    if not replace and round_obj:
        # ROUND-ONLY edit (legacy normalization): record the calibration round
        # without touching the profile lines.
        from backend.visual_taste import record_calibration_round

        try:
            rr = record_calibration_round(
                image_name=str(round_obj.get("image") or ""),
                predictions=dict(round_obj.get("predictions") or {}),
                verdict=str(round_obj.get("verdict") or ""),
                agreements=dict(round_obj.get("agreements") or {}),
                self_score_notes=str(round_obj.get("self_score_notes") or ""),
            )
            return {"ok": True, "message": "Calibration round recorded.", "round_recorded": rr.get("ok", False), "rounds_total": rr.get("rounds", 0)}
        except Exception as exc:
            return {"ok": False, "error": f"Could not record the calibration round: {exc}"}
    if replace.startswith("- "):
        replace = replace[2:].strip()
    if ": " not in replace:
        return {"ok": False, "error": "The replacement must be a single `key: value` line (e.g. `breast_shape: <new text>` or `notes: <new text>`)."}
    key, value = replace.split(": ", 1)
    key = key.strip()
    value = value.strip()
    updates: dict[str, str] = {}
    notes: str | None = None
    if key == "notes":
        notes = value
    else:
        updates[key] = value
    result = apply_profile_updates(updates, notes)
    if result.get("ok") and round_obj:
        try:
            rr = record_calibration_round(
                image_name=str(round_obj.get("image") or ""),
                predictions=dict(round_obj.get("predictions") or {}),
                verdict=str(round_obj.get("verdict") or ""),
                agreements=dict(round_obj.get("agreements") or {}),
                self_score_notes=str(round_obj.get("self_score_notes") or ""),
            )
            result["round_recorded"] = rr.get("ok", False)
            result["rounds_total"] = rr.get("rounds", 0)
        except Exception as exc:
            logger.error("[MemoryEdit] Could not record the calibration round (%s) — the profile update still applied.", exc)
            result["round_recorded"] = False
    result.setdefault("message", f"Taste profile updated ({', '.join(result.get('applied') or []) or 'no change'}).")
    return result


def _apply_open_question(op: str, section: str, kind: str, text: str, new_text: str = "") -> dict[str, Any]:
    """Apply ONE approved open-question edit (structured add/remove/replace).

    Open questions live in their OWN file (open_questions.json). The AI proposes
    an add, a remove, or a replace; the user approves; the app applies it. No
    find/replace — this removes the anchoring failure class entirely.
    """
    from backend.open_questions import add as _add, remove as _remove, replace as _replace

    op = str(op or "add").strip().lower()
    if op == "remove":
        return _remove(section, text)
    if op == "replace":
        # ONE card that swaps a queued question's text: `text` is the question
        # exactly as shown (the one being replaced) and `new_text` is its
        # replacement.
        return _replace(section, text, kind, new_text)
    # ALIAS (fix 2026-11-24, seen live: the AI wrote op "append", which failed
    # the whole add and silently dropped the idea). Treat "append" as "add" —
    # both mean "queue a new question". Any other unknown op is still rejected.
    if op in ("add", "append", ""):
        return _add(section, kind, text)
    return {"ok": False, "error": f"Unknown open-question op '{op}'. Use 'add', 'remove' or 'replace'."}


def apply_edit(
    target: str,
    find: str,
    replace: str,
    reason: str = "",
    episodes: list[str] | None = None,
    round: dict[str, Any] | None = None,
    field: str = "",
    append: str = "",
    op: str = "",
    section: str = "",
    kind: str = "",
    text: str = "",
    new_text: str = "",
) -> dict[str, Any]:
    """Dispatch ONE user-approved ``edit`` action to the right store.

    Returns ``{"ok": bool, ...}``. Unknown targets and non-verbatim finds are
    rejected with a clear message — the AI can only edit text it was shown.
    """
    target = str(target or "").strip()
    if not target:
        return {"ok": False, "error": f"The edit action needs a 'target' ({VALID_TARGETS_HINT})."}
    if target == "open_questions":
        return _apply_open_question(op, section, kind, text, new_text)
    if target == "prompt_template":
        from backend.assistant import apply_prompt_template_edit

        return apply_prompt_template_edit(find, replace)
    if target == "system_rules":
        from backend.assistant import apply_system_rules_edit

        return apply_system_rules_edit(find, replace)
    if target == "guidelines":
        from backend.assistant import apply_guidelines_edit
        from backend.model_tracking import mark_episodes_distilled

        result = apply_guidelines_edit(find, replace)
        if result.get("ok") and episodes:
            result["episodes_marked"] = mark_episodes_distilled([str(e) for e in episodes])
        return result
    if target == "nano_banana_guidelines":
        from backend.assistant import apply_nano_banana_guidelines_edit

        return apply_nano_banana_guidelines_edit(find, replace)
    if target == "knowledge":
        from backend.assistant import apply_knowledge_edit

        return apply_knowledge_edit(find, replace)
    if target == "taste_profile":
        return _apply_taste_profile(find, replace, round)
    if target.startswith("model:"):
        return _apply_model_knowledge(target[len("model:"):], find, replace, field=field, append=append, op=op)
    return {"ok": False, "error": f"Unknown edit target '{target}'. Valid targets: {VALID_TARGETS_HINT}."}

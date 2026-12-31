"""Open questions — the experiment queue, in its OWN file (user decision 2026-10-01).

WHY A SEPARATE FILE: open questions used to live as "Open questions:" blocks
inside assistant_guidelines.md. Reading them relied on marker-scanning and
writing them relied on find/replace anchoring — both fragile — and they rode
along in every guidelines section fetch, so a normal generation physically saw
unconfirmed hypotheses. Moving them into their own file fixes all three:

- the file is STRUCTURED data (no marker scanning),
- writes use a STRUCTURED add/remove form (no find/replace anchoring),
- a normal generation NEVER sees them (they are not in any guidelines section).

The file lives NEXT TO THE EXE (the ONE data store, via backend.data_paths) and
is seeded from the bundled template on first run. Writes go through the SAME
edit approval system as every other memory edit (NO auto-write).

Shape:
    {"sections": {"<section title>": [{"kind": "visual", "text": "...", "added_ts": 123.0}]}}

All log messages are prefixed [OpenQuestions] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("OpenQuestions")

OPEN_QUESTIONS_FILENAME = "open_questions.json"

# The kind tags an open question may carry (user mandate 2026-09-23).
VALID_KINDS = ("visual", "model", "lora", "prompt", "setting")

_HEADING_RE = re.compile(r"^#{1,3}\s+(.*)$")
_KIND_RE = re.compile(r"^\[([A-Za-z]+)\]\s*(.*)$")


def _template_path() -> Path:
    """The bundled template (frozen: _MEIPASS/backend; source: backend/)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "backend" / OPEN_QUESTIONS_FILENAME
    return Path(__file__).resolve().parent / OPEN_QUESTIONS_FILENAME


def _path() -> Path:
    """The LIVE open-questions file next to the exe (the ONE data store).

    Seeded from the bundled template on first run; after that the copy next to
    the exe is authoritative and survives restarts.
    """
    from backend.data_paths import data_file

    live = data_file(OPEN_QUESTIONS_FILENAME)
    if live.exists():
        return live
    bundled = _template_path()
    try:
        if bundled.exists():
            shutil.copyfile(bundled, live)
            logger.info("[OpenQuestions] Seeded the editable open-questions file at %s from the bundled template.", live)
            return live
    except Exception as exc:
        logger.error("[OpenQuestions] Could NOT seed %s from %s (%s) — starting empty.", live, bundled, exc)
    return live


def load() -> dict[str, Any]:
    """Read the open-questions file. Returns {"sections": {}} if missing/corrupt."""
    path = _path()
    if not path.exists():
        return {"sections": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("sections"), dict):
            return {"sections": {}}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[OpenQuestions] Could not read %s (%s) — starting empty.", path, exc)
        return {"sections": {}}


def save(data: dict[str, Any]) -> None:
    """Write the open-questions file (atomic-ish: temp then rename)."""
    path = _path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[OpenQuestions] Could not write %s: %s", path, exc)


def _norm(text: Any) -> str:
    """Normalize a question's text for dedupe/removal matching."""
    return re.sub(r"\s+", " ", str(text or "").strip()).lower()


def _parse_kind(text: str) -> tuple[str, str]:
    """Split a leading '[kind]' tag off a question line. Returns (kind, text)."""
    m = _KIND_RE.match(str(text or "").strip())
    if m:
        kind = m.group(1).strip().lower()
        if kind in VALID_KINDS:
            return kind, m.group(2).strip()
    return "", str(text or "").strip()


def _strip_kind_tag(text: Any) -> str:
    """Drop a leading '[kind]' tag from a question's text.

    The fetch renders every question as "[kind] text" and the AI is told to
    copy the question EXACTLY as shown, so the tag arrives inside the text.
    The tag belongs in the separate `kind` field and must never be stored in
    (or matched against) the text itself.
    """
    return _parse_kind(str(text or ""))[1]


def add(section: str, kind: str, text: str) -> dict[str, Any]:
    """Append ONE open question to a section (dedupe by normalized text)."""
    section = str(section or "").strip()
    tag_kind, text = _parse_kind(text)
    text = str(text or "").strip()
    if not section:
        return {"ok": False, "error": "An open question needs a section (the guidelines section it belongs to)."}
    if not text:
        return {"ok": False, "error": "An open question needs text."}
    kind = str(kind or "").strip().lower() or tag_kind
    if kind and kind not in VALID_KINDS:
        return {"ok": False, "error": f"Unknown question kind '{kind}'. Valid kinds: {', '.join(VALID_KINDS)}."}
    data = load()
    sections = data.setdefault("sections", {})
    qs = sections.setdefault(section, [])
    norm = _norm(text)
    if any(_norm(q.get("text")) == norm for q in qs):
        return {"ok": False, "error": f"That open question is already recorded in '{section}'."}
    qs.append({"kind": kind, "text": text, "added_ts": time.time()})
    save(data)
    logger.info("[OpenQuestions] Added an open question to '%s' (kind=%s).", section, kind or "none")
    return {"ok": True, "message": f"Open question added to '{section}'."}


def remove(section: str, text: str) -> dict[str, Any]:
    """Remove ONE open question from a section (match by normalized text)."""
    section = str(section or "").strip()
    text = _strip_kind_tag(text)
    if not section or not text:
        return {"ok": False, "error": "Removing an open question needs both the section and the question text."}
    data = load()
    sections = data.get("sections") or {}
    qs = sections.get(section)
    if not isinstance(qs, list):
        return {"ok": False, "error": f"No open questions recorded for section '{section}'."}
    norm = _norm(text)
    kept = [q for q in qs if _norm(q.get("text")) != norm]
    if len(kept) == len(qs):
        return {"ok": False, "error": f"That open question was not found in '{section}' — copy its text exactly as shown."}
    sections[section] = kept
    save(data)
    logger.info("[OpenQuestions] Removed an open question from '%s'.", section)
    return {"ok": True, "message": f"Open question removed from '{section}'."}


def _title_prefix(s: str) -> str:
    n = _norm(s)
    for sep in (":", "("):
        if sep in n:
            n = n.split(sep, 1)[0]
    return n.strip()


def replace(section: str, old_text: str, kind: str, new_text: str) -> dict[str, Any]:
    """Update ONE open question in place (structured, no find/replace anchoring).

    ONE card that swaps a queued question's text (and optionally its kind)
    without a separate remove + add. Matches the old text by normalized
    comparison, so the AI copies the question exactly as the fetch showed it.
    """
    section = str(section or "").strip()
    tag_kind, old_text = _parse_kind(old_text)
    _, new_text = _parse_kind(new_text)
    old_text = str(old_text or "").strip()
    new_text = str(new_text or "").strip()
    if not section or not old_text or not new_text:
        return {"ok": False, "error": "Updating an open question needs the section, the old text (in `text`) and the new text (in `new_text`)."}
    kind = str(kind or "").strip().lower() or tag_kind
    if kind and kind not in VALID_KINDS:
        return {"ok": False, "error": f"Unknown question kind '{kind}'. Valid kinds: {', '.join(VALID_KINDS)}."}
    data = load()
    sections = data.get("sections") or {}
    qs = sections.get(section)
    if not isinstance(qs, list):
        return {"ok": False, "error": f"No open questions recorded for section '{section}'."}
    norm = _norm(old_text)
    hit = next((q for q in qs if isinstance(q, dict) and _norm(q.get("text")) == norm), None)
    used_prefix = None
    if hit is None:
        for candidate in (old_text, new_text):
            prefix = _title_prefix(candidate)
            if len(prefix) < 12:
                continue
            matches = [
                q for q in qs
                if isinstance(q, dict) and (
                    _title_prefix(q.get("text") or "") == prefix
                    or _norm(q.get("text") or "").startswith(prefix)
                )
            ]
            if len(matches) == 1:
                hit = matches[0]
                used_prefix = prefix
                break
    if hit is None:
        return {"ok": False, "error": f"That open question was not found in '{section}' — copy its text exactly as shown."}
    hit["text"] = new_text
    if kind:
        hit["kind"] = kind
    hit["updated_ts"] = time.time()
    sections[section] = qs
    save(data)
    if used_prefix is not None:
        logger.info("[OpenQuestions] Replaced an open question in '%s' via unambiguous title-prefix fallback ('%s').", section, used_prefix)
    else:
        logger.info("[OpenQuestions] Replaced an open question in '%s'.", section)
    return {"ok": True, "message": f"Open question updated in '{section}'."}


def render_for_ai() -> str:
    """Render every section's open questions as plain text for the AI."""
    data = load()
    sections = data.get("sections") or {}
    lines: list[str] = []
    total = 0
    for title, qs in sections.items():
        if not isinstance(qs, list) or not qs:
            continue
        lines.append(f"  ## {title}")
        for q in qs:
            if not isinstance(q, dict):
                continue
            kind = str(q.get("kind") or "").strip()
            text = str(q.get("text") or "").strip()
            if not text:
                continue
            tag = f"[{kind}] " if kind else ""
            lines.append(f"  - {tag}{text}")
            total += 1
    if not lines:
        return "(no open questions recorded — 0)"
    return "\n".join(lines)


def migrate_from_guidelines() -> dict[str, Any]:
    """ONE-TIME: move any 'Open questions:' blocks out of the guidelines file.

    Idempotent and safe: it only runs when the guidelines still contain an
    'Open questions:' block, backs the guidelines file up first, and strips
    ONLY those blocks. Returns {"ok", "migrated"}.
    """
    try:
        from backend.assistant import _guidelines_path
    except Exception as exc:
        return {"ok": False, "error": f"could not import the guidelines path: {exc}"}
    path = _guidelines_path()
    if not path.exists():
        return {"ok": True, "migrated": 0}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"could not read the guidelines file: {exc}"}
    if "open questions:" not in text.lower():
        return {"ok": True, "migrated": 0}

    lines = text.split("\n")
    out_lines: list[str] = []
    current_section = ""
    # Build a FRESH sections dict from the guidelines' blocks — the live blocks
    # ARE the current questions, so do NOT merge the template defaults in.
    sections: dict[str, list[dict[str, Any]]] = {}
    migrated = 0
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = _HEADING_RE.match(ln)
        if m:
            current_section = m.group(1).strip()
            out_lines.append(ln)
            i += 1
            continue
        if ln.strip().lower().startswith("open questions:"):
            # Capture the block up to the next heading (or EOF) and drop it.
            i += 1
            block_lines: list[str] = []
            while i < len(lines) and not _HEADING_RE.match(lines[i]):
                block_lines.append(lines[i])
                i += 1
            # Join WRAPPED question lines: a question starts with "-" or "[";
            # its continuation lines (no leading marker) are appended to it.
            questions: list[str] = []
            cur: str | None = None
            for b in block_lines:
                s = b.strip()
                if not s:
                    continue
                if s.startswith("-") or s.startswith("["):
                    if cur is not None:
                        questions.append(cur)
                    cur = s.lstrip("-").strip()
                elif cur is not None:
                    cur = f"{cur} {s}"
            if cur is not None:
                questions.append(cur)
            for qtext in questions:
                if qtext and not qtext.lower().startswith("(none"):
                    kind, body = _parse_kind(qtext)
                    if body:
                        qs = sections.setdefault(current_section or "(unsectioned)", [])
                        if not any(_norm(q.get("text")) == _norm(body) for q in qs):
                            qs.append({"kind": kind, "text": body, "added_ts": time.time()})
                            migrated += 1
            continue
        out_lines.append(ln)
        i += 1

    if migrated:
        save({"sections": sections})
        try:
            backup = path.with_suffix(path.suffix + ".pre-openq-migration")
            shutil.copyfile(path, backup)
            path.write_text("\n".join(out_lines), encoding="utf-8")
            logger.info(
                "[OpenQuestions] Migrated %d open question(s) out of the guidelines into %s (guidelines backed up to %s).",
                migrated, _path(), backup,
            )
        except OSError as exc:
            logger.error("[OpenQuestions] Migrated %d question(s) but could NOT rewrite the guidelines file: %s", migrated, exc)
            return {"ok": False, "error": f"migrated {migrated} but could not rewrite the guidelines: {exc}"}
    return {"ok": True, "migrated": migrated}

"""backend/reports_store.py — the in-app REPORTS store (2026-11-24).

=== Why this exists ===
The user files bug reports and feature requests FROM INSIDE the app (the
Reports view behind the rail's flag button) instead of hand-editing a
markdown file. Every report is appended to a dedicated reports file in the
ONE data store (`backend/data_paths.py`), newest first, with an optional set
of screenshots saved beside it. The AI coding agent reads that file in a
later chat and works the reports (see `reference/rules/02-reports.md`).

THE FILE IS THE USER'S SPEC — NOT APP CODE. It lives in the app data folder
(`dist/Reports_to_make.md` for both source and packaged runs) and is never
committed (it is personal user data, and `dist/` is gitignored).

=== Safety ===
* Every write first copies the PREVIOUS file contents into
  `reports-backups/Reports_to_make.previous.md`, and an explicit Save also
  drops a timestamped copy (capped at 25), so a bad save is always undoable.
* Every mutation re-reads the file immediately before writing (read-modify-
  write) and holds ONE process-wide lock, so two callers can never clobber
  each other.
* A block with TWO `Status:` lines keeps the FIRST one (a duplicate is a
  stale rebuild artifact; the user's real status sits first).

All log messages use the `[Reports]` prefix and plain English, per AGENTS.md.
"""
from __future__ import annotations

import base64
import binascii
import logging
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("Reports")

REPORTS_FILENAME = "Reports_to_make.md"
REPORTS_DIRNAME = "reports"
BACKUPS_DIRNAME = "reports-backups"

MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024
MAX_SCREENSHOTS_PER_REPORT = 8

# The report status vocabulary (the same six tiers the panel colours):
#   OPEN                 - filed; not worked on yet (the app files it this way).
#   PENDING VERIFICATION - the fix is IMPLEMENTED but not yet proved on the live app.
#   FIXED                - implemented AND proved with hard evidence on the live app.
#   Verified Failure     - implemented but the LIVE app proves it still broken.
#   TRACKING             - a working feature under a long-term regression watch.
#   Suspended            - deliberately ignored: no verification, no fixes.
STATUS_OPEN = "OPEN"
STATUS_PENDING = "PENDING VERIFICATION"
STATUS_FIXED = "FIXED"
STATUS_VERIFIED_FAILURE = "Verified Failure"
STATUS_TRACKING = "TRACKING"
STATUS_SUSPENDED = "Suspended"
STATUS_CHOICES = (
    STATUS_OPEN,
    STATUS_PENDING,
    STATUS_FIXED,
    STATUS_VERIFIED_FAILURE,
    STATUS_TRACKING,
    STATUS_SUSPENDED,
)

_IO_LOCK = threading.Lock()

_REPORT_HEADING_RE = re.compile(r"^###\s+Report\s+[\u2014\u2013-]\s+(.+)$")
_HEADING_LINE_RE = re.compile(r"^##?\s+")


# ------------------------------------------------------------------ paths


def _store_dir() -> Path:
    from backend.data_paths import data_dir

    return data_dir()


def reports_file() -> Path:
    """The report markdown file in the app's ONE data store."""
    return _store_dir() / REPORTS_FILENAME


def reports_dir() -> Path:
    """Where attached screenshots are saved."""
    return _store_dir() / REPORTS_DIRNAME


def backups_dir() -> Path:
    return _store_dir() / BACKUPS_DIRNAME


SEED_CONTENT = (
    "# Reports to Make\n"
    "\n"
    "Reports filed from the dashboard's Reports panel. Each block starts with\n"
    "`### Report`; the AI coding agent may only change a report's `Status:` line\n"
    "(see `reference/rules/02-reports.md`).\n"
    "\n"
    "## Reports\n"
)


def ensure_store() -> None:
    """Create the reports folder and seed the report file if it is absent."""
    try:
        reports_dir().mkdir(parents=True, exist_ok=True)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("[Reports] Could not create the screenshots folder: %s", exc)
    try:
        path = reports_file()
        if not path.exists():
            path.write_text(SEED_CONTENT, encoding="utf-8")
            logger.info("[Reports] Created the reports file at %s.", path)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("[Reports] Could not seed the reports file: %s", exc)


# ------------------------------------------------------------------ stamps


def human_stamp(when: datetime | None = None) -> str:
    """`YYYY-MM-DD HH:MM:SS` — the stamp in a report heading.

    The seconds are part of the heading ON PURPOSE: the heading line is the
    report's identity in the panel (edit/delete match it exactly), so two
    reports filed in the same minute must never collide.
    """
    d = when or datetime.now()
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d} {d.hour:02d}:{d.minute:02d}:{d.second:02d}"


def file_stamp(when: datetime | None = None) -> str:
    """`YYYY-MM-DD-HHMMSS` — filesystem-safe stamp for backups and screenshots."""
    d = when or datetime.now()
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}-{d.hour:02d}{d.minute:02d}{d.second:02d}"


def _prune_folder(folder: Path, prefix: str, keep: int) -> None:
    try:
        entries = sorted(
            (p for p in folder.iterdir() if p.name.startswith(prefix) and p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in entries[keep:]:
            try:
                old.unlink()
            except Exception:  # pragma: no cover - best effort
                pass
    except Exception:  # pragma: no cover - folder may not exist yet
        pass


# ------------------------------------------------------------------ parsing


def normalize_status(raw: Any) -> str:
    """Map a written status onto the canonical tier; unknown text is kept."""
    s = str(raw if raw is not None else "").strip()
    u = s.upper()
    if not u:
        return STATUS_OPEN
    if u == STATUS_FIXED:
        return STATUS_FIXED
    if u.startswith("TRACKING"):
        return STATUS_TRACKING
    if u.startswith("VERIFIED"):
        return STATUS_VERIFIED_FAILURE
    if u.startswith("SUSPENDED"):
        return STATUS_SUSPENDED
    if u.startswith("PENDING"):
        return STATUS_PENDING
    if u == STATUS_OPEN:
        return STATUS_OPEN
    return s


def parse_reports(content: str) -> list[dict[str, Any]]:
    """Parse the report blocks out of the file, in file order (newest first)."""
    reports: list[dict[str, Any]] = []
    if not content:
        return reports
    cur: dict[str, Any] | None = None
    for line in str(content).splitlines():
        m = _REPORT_HEADING_RE.match(line)
        if m:
            if cur:
                reports.append(cur)
            cur = {
                "heading": line.strip(),
                "stamp": m.group(1).strip(),
                "status": "",
                "priority": "",
                "tags": [],
                "titleText": "",
                "screenshots": [],
                "trackAfterFix": False,
                "textLines": [],
            }
            continue
        if not cur:
            continue
        st = re.match(r"^Status:\s*(.+)$", line, re.IGNORECASE)
        if st:
            parsed = normalize_status(st.group(1))
            if cur["status"]:
                logger.warning(
                    "[Reports] The report \"%s\" has more than one Status line "
                    "(\"%s\" then \"%s\") — using the first.",
                    cur["heading"], cur["status"], parsed,
                )
            else:
                cur["status"] = parsed
            continue
        pr = re.match(r"^Priority:\s*(.+)$", line, re.IGNORECASE)
        if pr:
            cur["priority"] = pr.group(1).strip()
            continue
        tg = re.match(r"^Tags:\s*(.+)$", line, re.IGNORECASE)
        if tg:
            cur["tags"] = [t.strip() for t in re.split(r"[,;]", tg.group(1)) if t.strip()]
            continue
        ti = re.match(r"^Title:\s*(.+)$", line, re.IGNORECASE)
        if ti:
            cur["titleText"] = ti.group(1).strip()
            continue
        sc = re.match(r"^Screenshot:\s*(.+)$", line, re.IGNORECASE)
        if sc:
            shot = sc.group(1).strip()
            if shot and shot not in cur["screenshots"]:
                cur["screenshots"].append(shot)
            continue
        tk = re.match(r"^Track After Fix:\s*(.+)$", line, re.IGNORECASE)
        if tk:
            cur["trackAfterFix"] = bool(re.match(r"^(yes|true|on|1)$", tk.group(1).strip(), re.IGNORECASE))
            continue
        cur["textLines"].append(line)
    if cur:
        reports.append(cur)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in reports:
        if r["heading"] in seen:
            logger.warning(
                "[Reports] Two reports share the heading \"%s\" — edits and deletes will "
                "address the FIRST one. Rename one heading by hand to separate them.",
                r["heading"],
            )
        seen.add(r["heading"])
        out.append({
            "heading": r["heading"],
            "stamp": r["stamp"],
            "title": r["titleText"] or r["stamp"],
            "titleText": r["titleText"],
            "status": r["status"] or STATUS_OPEN,
            "priority": r["priority"],
            "tags": r["tags"],
            "screenshots": list(r["screenshots"]),
            "trackAfterFix": bool(r["trackAfterFix"]),
            "text": "\n".join(r["textLines"]).strip(),
        })
    return out


def _clean_heading(heading: Any) -> str:
    return str(heading if heading is not None else "").strip()


def _clean_tags(tags: Any) -> list[str]:
    if isinstance(tags, str):
        tags = [t for t in re.split(r"[,;]", tags)]
    if not isinstance(tags, (list, tuple)):
        return []
    return [str(t).strip() for t in tags if str(t).strip()]


def _clean_shots(shots: Any) -> list[str]:
    if shots is None:
        return []
    if isinstance(shots, str):
        shots = [shots]
    if not isinstance(shots, (list, tuple)):
        return []
    cleaned: list[str] = []
    for raw in shots:
        rel = str(raw or "").replace("\\", "/").strip()
        rel = re.sub(r"^reports/", "", rel)
        if rel and f"reports/{rel}" not in cleaned:
            cleaned.append(f"reports/{rel}")
    return cleaned[:MAX_SCREENSHOTS_PER_REPORT]


def build_report_block(
    title: Any,
    text: Any,
    screenshots: Any,
    tags: Any,
    priority: Any,
    when: datetime | None = None,
    track_after_fix: bool = False,
    status: str = STATUS_OPEN,
    heading: str | None = None,
) -> list[str]:
    """Build the lines of ONE report block (no trailing blank line).

    `heading` keeps an EXISTING heading verbatim (an edit must never move a
    report's identity); when omitted a fresh stamped heading is generated.
    """
    lines = [heading or f"### Report \u2014 {human_stamp(when)}", f"Status: {status or STATUS_OPEN}"]
    prio = str(priority or "").strip()
    if prio:
        lines.append(f"Priority: {prio}")
    tag_list = _clean_tags(tags)
    if tag_list:
        lines.append("Tags: " + ", ".join(tag_list))
    title_text = str(title or "").strip()
    if title_text:
        lines.append(f"Title: {title_text}")
    if track_after_fix:
        lines.append("Track After Fix: yes")
    for shot in _clean_shots(screenshots):
        lines.append(f"Screenshot: {shot}")
    lines.append("")
    body = str(text if text is not None else "")
    lines.extend(body.splitlines())
    return lines


def insert_report_into_content(content: str, block_lines: list[str]) -> str:
    """Insert a block under `## Reports`, newest first (creating the section if absent)."""
    lines = str(content if content is not None else "").splitlines()
    try:
        h_idx = next(i for i, l in enumerate(lines) if l.strip() == "## Reports")
    except StopIteration:
        h_idx = -1
    if h_idx >= 0:
        head = lines[: h_idx + 1]
        rest = lines[h_idx + 1:]
        while rest and not rest[0].strip():
            rest.pop(0)
        return "\n".join(head + [""] + block_lines + [""] + rest)
    return "\n".join(["## Reports", ""] + block_lines + [""] + lines)


def _find_block_end(lines: list[str], heading_index: int) -> int:
    for i in range(heading_index + 1, len(lines)):
        if _REPORT_HEADING_RE.match(lines[i]):
            return i
        if _HEADING_LINE_RE.match(lines[i]):
            return i
    return len(lines)


# ------------------------------------------------------------------ I/O


def read_content() -> str:
    try:
        path = reports_file()
        return path.read_text(encoding="utf-8") if path.exists() else ""
    except Exception as exc:
        logger.warning("[Reports] Could not read the reports file: %s", exc)
        return ""


def _write_content(content: str, snapshot: bool = True) -> dict[str, Any]:
    """Write the file atomically, backing up the previous copy first."""
    path = reports_file()
    prev = ""
    try:
        if path.exists():
            prev = path.read_text(encoding="utf-8")
    except Exception:
        prev = ""
    if prev == content:
        return {"ok": True, "bytes": len(content.encode("utf-8")), "unchanged": True}
    if prev:
        try:
            bdir = backups_dir()
            bdir.mkdir(parents=True, exist_ok=True)
            (bdir / "Reports_to_make.previous.md").write_text(prev, encoding="utf-8")
            if snapshot:
                (bdir / f"Reports_to_make.{file_stamp()}.md").write_text(prev, encoding="utf-8")
                _prune_folder(bdir, "Reports_to_make.", 25)
        except Exception as exc:
            logger.warning("[Reports] Could not write a backup before saving: %s (save continues).", exc)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    except Exception as exc:
        logger.error("[Reports] Could not save the reports file: %s", exc)
        return {"ok": False, "reason": str(exc)[:200]}
    return {"ok": True, "bytes": len(content.encode("utf-8")), "unchanged": False}


def list_reports() -> dict[str, Any]:
    with _IO_LOCK:
        content = read_content()
    reports = parse_reports(content)
    return {
        "ok": True,
        "reports": reports,
        "file": str(reports_file()),
        "count": len(reports),
    }


def append_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Append ONE new report (Status: OPEN) at the top of the section."""
    p = payload or {}
    body = str(p.get("text") if p.get("text") is not None else "").strip()
    title = str(p.get("title") if p.get("title") is not None else "").strip()
    if not body and not title:
        return {"ok": False, "reason": "Write what happened (or at least a title) before submitting."}
    shots = _clean_shots(p.get("screenshots") if p.get("screenshots") is not None else p.get("screenshot"))
    with _IO_LOCK:
        content = read_content()
        # THE HEADING IS THE REPORT'S IDENTITY: make it unique even when two
        # reports are filed inside the same second (the panel edits/deletes by
        # an exact heading match).
        existing_headings = {r["heading"] for r in parse_reports(content)}
        stamp = human_stamp()
        heading = f"### Report \u2014 {stamp}"
        suffix = 2
        while heading in existing_headings:
            heading = f"### Report \u2014 {stamp} ({suffix})"
            suffix += 1
        block = build_report_block(
            title=title,
            text=body,
            screenshots=shots,
            tags=p.get("tags"),
            priority=p.get("priority"),
            track_after_fix=bool(p.get("trackAfterFix")),
            status=STATUS_OPEN,
            heading=heading,
        )
        out = insert_report_into_content(content, block)
        result = _write_content(out, snapshot=True)
    if not result.get("ok"):
        return {"ok": False, "reason": result.get("reason") or "unknown"}
    logger.info(
        "[Reports] Filed a new report \"%s\" (%d screenshot%s, priority %s, tags %s).",
        title or "(untitled)", len(shots), "" if len(shots) == 1 else "s",
        (p.get("priority") or "none"), ", ".join(_clean_tags(p.get("tags"))) or "none",
    )
    return {"ok": True, "bytes": result.get("bytes"), "file": str(reports_file())}


def update_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Replace ONE block by its heading, preserving every field the caller omits."""
    p = payload or {}
    heading = _clean_heading(p.get("heading"))
    if not heading:
        return {"ok": False, "reason": "missing-heading"}
    with _IO_LOCK:
        content = read_content()
        lines = content.splitlines()
        try:
            h_idx = next(i for i, l in enumerate(lines) if l.strip() == heading)
        except StopIteration:
            return {"ok": False, "reason": "report-not-found"}
        end = _find_block_end(lines, h_idx)
        existing = next((r for r in parse_reports(content) if r["heading"] == heading), None)
        if existing is None:
            return {"ok": False, "reason": "report-not-found"}
        status = normalize_status(p["status"]) if p.get("status") else existing["status"]
        final_title = p["title"] if p.get("title") is not None else existing["titleText"]
        final_text = p["text"] if p.get("text") is not None else existing["text"]
        final_tags = p["tags"] if p.get("tags") is not None else existing["tags"]
        final_priority = p["priority"] if p.get("priority") is not None else existing["priority"]
        final_shots = (
            p["screenshots"] if p.get("screenshots") is not None
            else (p["screenshot"] if p.get("screenshot") is not None else existing["screenshots"])
        )
        final_track = (
            bool(p["trackAfterFix"]) if p.get("trackAfterFix") is not None
            else bool(existing["trackAfterFix"])
        )
        new_block = build_report_block(
            title=final_title,
            text=final_text,
            screenshots=final_shots,
            tags=final_tags,
            priority=final_priority,
            track_after_fix=final_track,
            status=status,
            heading=heading,
        )
        # Keep ONE blank line between the rebuilt block and the next one, so an
        # edit never glues two reports together.
        trailing = [""] if end < len(lines) else []
        out = "\n".join(lines[:h_idx] + new_block + trailing + lines[end:])
        result = _write_content(out, snapshot=True)
    if not result.get("ok"):
        return {"ok": False, "reason": result.get("reason") or "unknown"}
    logger.info("[Reports] Updated the report \"%s\" (status %s).", heading, status)
    return {"ok": True, "bytes": result.get("bytes")}


def delete_report(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove ONE block (and its surrounding blank line) by its heading."""
    p = payload or {}
    heading = _clean_heading(p.get("heading"))
    if not heading:
        return {"ok": False, "reason": "missing-heading"}
    with _IO_LOCK:
        lines = read_content().splitlines()
        try:
            h_idx = next(i for i, l in enumerate(lines) if l.strip() == heading)
        except StopIteration:
            return {"ok": False, "reason": "report-not-found"}
        end = _find_block_end(lines, h_idx)
        start = h_idx
        if start > 0 and not lines[start - 1].strip():
            # Keep the blank line that separates the section heading from its
            # first report; drop a blank that belonged only to the deleted block.
            if start - 2 >= 0 and lines[start - 2].strip() == "## Reports":
                pass
            else:
                start -= 1
        stop = end
        while stop < len(lines) and not lines[stop].strip():
            stop += 1
        result = _write_content("\n".join(lines[:start] + lines[stop:]), snapshot=True)
    if not result.get("ok"):
        return {"ok": False, "reason": result.get("reason") or "unknown"}
    logger.info("[Reports] Deleted the report \"%s\".", heading)
    return {"ok": True, "bytes": result.get("bytes")}


# ------------------------------------------------------------------ screenshots


def _ext_for(mime: str, filename: str) -> str:
    name = str(filename or "").lower()
    if name.endswith(".png"):
        return "png"
    if name.endswith((".jpg", ".jpeg")):
        return "jpg"
    if name.endswith(".webp"):
        return "webp"
    m = str(mime or "").lower()
    if "png" in m:
        return "png"
    if "webp" in m:
        return "webp"
    return "jpg"


def save_screenshot(filename: Any, mime: Any, data_b64: Any) -> dict[str, Any]:
    """Decode a base64 image and save it into the store's reports folder."""
    raw = str(data_b64 if data_b64 is not None else "").strip()
    if not raw:
        return {"ok": False, "reason": "empty-image"}
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        logger.warning("[Reports] A screenshot payload was not valid base64: %s", exc)
        return {"ok": False, "reason": "invalid-image-data"}
    if not blob:
        return {"ok": False, "reason": "empty-image"}
    if len(blob) > MAX_SCREENSHOT_BYTES:
        return {
            "ok": False,
            "reason": f"the image is too large ({(len(blob) / (1024 * 1024)):.1f} MB; the limit is "
                      f"{MAX_SCREENSHOT_BYTES // (1024 * 1024)} MB)",
        }
    ext = _ext_for(mime, filename)
    name = f"shot-{file_stamp()}-{secrets.token_hex(2)}.{ext}"
    try:
        folder = reports_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(blob)
    except Exception as exc:
        logger.error("[Reports] Could not save the screenshot: %s", exc)
        return {"ok": False, "reason": str(exc)[:200]}
    rel = f"reports/{name}"
    logger.info("[Reports] Saved a screenshot to \"%s\" (%d bytes).", rel, len(blob))
    return {"ok": True, "relPath": rel, "url": f"/reports/{name}", "bytes": len(blob)}
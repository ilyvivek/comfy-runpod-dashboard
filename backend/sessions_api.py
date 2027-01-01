"""Create-view chat sessions API (`sessions.json` in the unified live data folder).

Manages session metadata, date grouping (`Tonight`, `Yesterday`, date, `Earlier`),
active session switching, instant smart auto-naming from the first prompt, and
per-session experiment/thumbnail/cost summaries.

All log lines use the [Sessions] prefix in plain English.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

from urllib.parse import parse_qs, quote, unquote, urlsplit
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import session_ctx
from backend.data_paths import data_dir, data_file

logger = logging.getLogger("Sessions")

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

SESSIONS_FILE = "sessions.json"
_lock = threading.Lock()

_LEAD_FILLER_RE = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+|would you\s+|i want(?:\s+you)?\s+to\s+|"
    r"help me\s+|let'?s\s+|try\s+|just\s+|"
    r"(?:generate|create|make|render|draw|paint|produce|build|show|give)(?:\s+me)?\s+|"
    r"(?:an?\s+)?(?:image|photo|picture|portrait|shot|scene|render|series|batch)\s+of\s+)+",
    re.IGNORECASE,
)
_TAIL_COUNT_RE = re.compile(
    r"(?:\s*[—\-–,:]\s*|\s+)(?:\d+\s+(?:images?|pics?|photos?|shots?|variants?|seeds?)|"
    r"\d{3,4}\s*[x×]\s*\d{3,4}|with\s+same\s+seeds?)\s*$",
    re.IGNORECASE,
)
_LOWER_WORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or", "the", "to", "with"}
_PRESERVE_UPPER = {"lora", "loras", "cfg", "gpu", "vram", "vae", "sdxl", "krea", "ai", "2d", "3d", "4k", "hd"}


# ---- Storage caps (2026-12-18): a session now stores the AI's own memory, the rendered
# chat, and its own outputs so a resumed session continues exactly where it stopped. ----
MAX_MESSAGES = 400          # plain-text chat lines kept per session (was 80)
MAX_HISTORY = 240           # AI-memory entries (user/assistant turns) kept per session
MAX_HISTORY_CHARS = 60000   # per history entry
MAX_TRANSCRIPT = 400        # transcript lines
MAX_CHAT_HTML = 600000      # characters of the rendered chat
MAX_INLINE_IMAGES = 80
MAX_OUTPUTS = 400           # per-session image / job records
MAX_ADDED_THUMBS = 200      # pictures added to a session from the Gallery


class SessionCreateRequest(BaseModel):
    title: str = Field(default="New session", max_length=120)
    is_experiment: bool = Field(default=False)
    like: str | None = None   # session id whose AI setup the new session takes over


class SessionPatchRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    named_by_ai: bool | None = None
    is_experiment: bool | None = None
    thumbs: list[str] | None = None
    add_thumbs: list[str] | None = None
    image_count: int | None = None
    cost_usd: float | None = None
    messages_count: int | None = None
    messages: list[dict[str, Any]] | None = None
    experiment_state: dict[str, Any] | None = None
    history: list[dict[str, Any]] | None = None
    transcript: list[str] | None = None
    chat_html: str | None = None
    inline_images: list[dict[str, Any]] | None = None
    outputs: list[dict[str, Any]] | None = None
    outputs_deleted: list[str] | None = None
    chat_meta: dict[str, Any] | None = None
    pinned: bool | None = None
    archived: bool | None = None


# A save holding only these does not change the session's "last used" time.
_QUIET_PATCH_FIELDS = {"pinned", "archived", "title", "named_by_ai"}


class SessionAutonameRequest(BaseModel):
    prompt: str = Field(default="", max_length=4000)


def _new_session(title: str = "New session", is_experiment: bool = False) -> dict[str, Any]:
    now = time.time()
    return {
        "id": f"ses_{uuid.uuid4().hex[:10]}",
        "title": (title or "New session").strip()[:120] or "New session",
        "named_by_ai": False,
        "created_at": now,
        "updated_at": now,
        "is_experiment": bool(is_experiment),
        "thumbs": [],
        "image_count": 0,
        "cost_usd": 0.0,
        "messages_count": 0,
        "messages": [],
        "experiment_state": {},
        "history": [],
        "transcript": [],
        "chat_html": "",
        "inline_images": [],
        "outputs": [],
        "outputs_deleted": [],
        "chat_meta": {},
        "pinned": False,
        "archived": False,
    }


def _load_unlocked() -> dict[str, Any]:
    path = data_file(SESSIONS_FILE)
    data: dict[str, Any] = {"version": 1, "active_id": "", "sessions": []}
    if path.exists():
        last_exc: Exception | None = None
        for attempt, delay in enumerate((0.08, 0.16, 0.32)):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("sessions"), list):
                    data["active_id"] = str(raw.get("active_id") or "")
                    data["sessions"] = [s for s in raw["sessions"] if isinstance(s, dict) and s.get("id")]
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.warning("[Sessions] Read attempt %d/3 failed for %s (%s: %s)", attempt + 1, path, type(exc).__name__, exc)
                time.sleep(delay)
        if last_exc is not None and path.exists():
            import shutil
            ts_tag = time.strftime("%Y%m%d_%H%M%S")
            corrupt_bak = path.with_name(f"{path.name}.corrupt_{ts_tag}")
            try:
                shutil.copy2(path, corrupt_bak)
                logger.error("[Sessions] Unreadable %s after 3 attempts (%s: %s); backed up to %s before starting fresh.", path, type(last_exc).__name__, last_exc, corrupt_bak)
            except Exception as bak_exc:
                logger.error("[Sessions] Unreadable %s after 3 attempts (%s: %s); backup to %s also failed (%s).", path, type(last_exc).__name__, last_exc, corrupt_bak, bak_exc)

    if not data["sessions"]:
        first = _new_session("New session", False)
        data["sessions"] = [first]
        data["active_id"] = first["id"]
        _save_unlocked(data)
        logger.info("[Sessions] Created default initial session %s.", first["id"])
    elif not any(s["id"] == data["active_id"] for s in data["sessions"]):
        data["active_id"] = data["sessions"][0]["id"]
        _save_unlocked(data)

    return data


def _save_unlocked(data: dict[str, Any]) -> None:
    path = data_file(SESSIONS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    # Write the whole file to a temp name, flush it to disk, then swap it in with one
    # rename: a crash or a closed window can never leave a half-written sessions.json.
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=1))
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    for attempt in range(5):
        try:
            tmp.replace(path)
            return
        except (PermissionError, OSError):
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def _thumb_key(url: str) -> tuple[str, str]:
    """(date, name) of a picture address, so the same picture matches whatever its &v= says."""
    try:
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if query.get("name"):
            return (query.get("date") or [""])[0], query["name"][0]
        path = [unquote(p) for p in parts.path.split("/") if p]
        if len(path) >= 2:
            return path[-2], path[-1]
    except ValueError:
        pass
    return "", url


def _added_thumbs(s: dict[str, Any]) -> list[str]:
    """Gallery pictures added to this session: one per picture, files that are gone left out."""
    stored = s.get("added_thumbs")
    if not isinstance(stored, list):
        return []
    out_root = data_dir() / "outputs"
    seen: set[tuple[str, str]] = set()
    added: list[str] = []
    for u in stored:
        if not isinstance(u, str) or not u:
            continue
        date, name = key = _thumb_key(u)
        if key in seen:
            continue
        seen.add(key)
        if date and out_root.is_dir() and not (out_root / date / name).is_file():
            continue
        added.append(u)
    return added


def _merge_added(s: dict[str, Any], own: list[str], own_keys: set[tuple[str, str]]) -> tuple[list[str], int]:
    """Preview strip = newest own picture, then added ones, then the other own ones (max 4).
    Also returns how many added pictures are not already among the session's own."""
    extra = [u for u in _added_thumbs(s) if _thumb_key(u) not in own_keys]
    return (own[:1] + extra + own[1:])[:4], len(extra)


def _clean_thumbs_and_count(s: dict[str, Any]) -> tuple[list[str], int, int]:
    """Deduplicate session outputs by image name and drop deleted or missing-on-disk files so
    the sessions rail never shows duplicate counts or broken thumbnails for older sessions."""
    deleted = {str(n) for n in (s.get("outputs_deleted") or []) if n}
    raw_outputs = [o for o in (s.get("outputs") or []) if isinstance(o, dict) and o.get("kind") != "pod"]
    out_root = data_dir() / "outputs"
    if raw_outputs:
        seen: set[str] = set()
        live: list[tuple[str, str]] = []
        for o in raw_outputs:
            if str(o.get("status") or "").lower() != "done":
                continue
            name = str(o.get("name") or "").strip()
            if not name or name in deleted or name in seen:
                continue
            date = str(o.get("date") or "").strip()
            if date and out_root.is_dir() and not (out_root / date / name).is_file():
                continue
            seen.add(name)
            live.append((date, name))
        thumbs = [
            f"/api/outputs/thumb?date={quote(d, safe='')}&name={quote(n, safe='')}"
            for d, n in reversed(live[-4:])
        ]
        _vids = sum(1 for _d, _n in live if _n.lower().endswith((".mp4", ".webm")))
        thumbs, extra = _merge_added(s, thumbs, set(live))
        return thumbs, len(live) + extra, _vids

    # Fallback for sessions without outputs array: deduplicate stored thumbs
    deduped: list[str] = []
    seen_u: set[str] = set()
    for u in (s.get("thumbs") or []):
        su = str(u)
        if not su or su in seen_u:
            continue
        seen_u.add(su)
        deduped.append(su)
    thumbs, extra = _merge_added(s, deduped, {_thumb_key(u) for u in deduped})
    return thumbs, int(s.get("image_count") or 0) + extra, int(s.get("video_count") or 0)


def _first_user_message(s: dict[str, Any]) -> str:
    """Short one-line first request, shown on rows that still carry the default name."""
    if s.get("title") not in ("New session", "New experiment"):
        return ""
    for m in s.get("messages") or []:
        if isinstance(m, dict) and m.get("role") == "user":
            text = str(m.get("text") or "")
            if text and not text.startswith("[FEEDBACK EPISODE"):
                return " ".join(text[:400].split())[:80]
    return ""


# ---- Empty sessions: nothing happened in them yet, so the list hides them and "New" reuses them. ----
_DEFAULT_TITLES = ("", "New session", "New experiment")
_VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_last_hidden_logged: int | None = None


class _NotWelcome(Exception):
    pass


class _WelcomeOnlyParser(HTMLParser):
    """Stops at the first top-level element or text that is not the welcome block."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0

    def _check_top(self, attrs: list[tuple[str, str | None]]) -> None:
        if self.depth == 0 and "chat-empty" not in str(dict(attrs).get("class") or "").split():
            raise _NotWelcome

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._check_top(attrs)
        if tag not in _VOID_TAGS:
            self.depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._check_top(attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag not in _VOID_TAGS:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if self.depth <= 0 and data.strip():
            raise _NotWelcome


def _is_welcome_only(chat_html: Any) -> bool:
    if not chat_html:
        return True
    try:
        parser = _WelcomeOnlyParser()
        parser.feed(str(chat_html))
        parser.close()
    except Exception:
        return False
    return True


def _is_empty_session(s: dict[str, Any]) -> bool:
    """True only when nothing at all happened in the session. Anything unfamiliar counts as "not empty"."""
    if str(s.get("title") or "") not in _DEFAULT_TITLES:
        return False
    if s.get("pinned") or s.get("archived"):   # the user filed it: never hidden or reused
        return False
    # Messages, AI memory, output/job/pod records and pictures (cost_usd is ignored: it is
    # copied from whatever pod happens to be running, not from something done in this session).
    for field in ("messages", "messages_count", "history", "transcript", "inline_images",
                  "outputs", "outputs_deleted", "thumbs", "added_thumbs", "image_count", "video_count"):
        if s.get(field):
            return False
    state = s.get("experiment_state") or {}
    if not isinstance(state, dict):
        return False
    for key, value in state.items():
        # exp_ids is a file-name -> image-ID lookup that the page carries from session to session.
        if not value or key == "exp_ids":
            continue
        if key == "ratings_migrated" and isinstance(value, bool):
            continue
        if key == "ratings_scale" and value in (5, 10):
            continue
        return False
    meta = s.get("chat_meta") or {}
    if not isinstance(meta, dict):
        return False
    if any(value and key not in ("conversation_id", "ai_config_id") for key, value in meta.items()):
        return False
    return _is_welcome_only(s.get("chat_html"))


def _public_session(s: dict[str, Any]) -> dict[str, Any]:
    thumbs, img_count, vid_count = _clean_thumbs_and_count(s)
    return {
        "id": s["id"],
        "title": str(s.get("title") or "New session"),
        "first_message": _first_user_message(s),
        "named_by_ai": bool(s.get("named_by_ai", False)),
        "created_at": float(s.get("created_at") or time.time()),
        "updated_at": float(s.get("updated_at") or s.get("created_at") or time.time()),
        "is_experiment": bool(s.get("is_experiment", False)),
        "pinned": bool(s.get("pinned", False)),
        "archived": bool(s.get("archived", False)),
        "thumbs": thumbs,
        "added_thumbs": _added_thumbs(s),
        "image_count": img_count,   # all finished outputs (videos included)
        "video_count": vid_count,   # how many of those are videos (2026-12-20)
        "cost_usd": round(float(s.get("cost_usd") or 0.0), 4),
        "messages_count": int(s.get("messages_count") or len(s.get("messages") or [])),
        "outputs_count": len(s.get("outputs") or []),
        "empty": _is_empty_session(s),
        "owned_keys": [str(o.get("k")) for o in (s.get("outputs") or []) if isinstance(o, dict) and o.get("k")][:MAX_OUTPUTS],
    }


def _full_session(s: dict[str, Any]) -> dict[str, Any]:
    """The public summary plus everything needed to resume the session."""
    out = _public_session(s)
    out["messages"] = list(s.get("messages") or [])
    out["experiment_state"] = dict(s.get("experiment_state") or {})
    out["history"] = list(s.get("history") or [])
    out["transcript"] = list(s.get("transcript") or [])
    out["chat_html"] = str(s.get("chat_html") or "")
    out["inline_images"] = list(s.get("inline_images") or [])
    out["outputs"] = list(s.get("outputs") or [])
    out["outputs_deleted"] = [str(n) for n in (s.get("outputs_deleted") or [])]
    out["chat_meta"] = dict(s.get("chat_meta") or {})
    return out


def _merge_general_sent(stored: Any, incoming: Any) -> dict[str, list[dict[str, Any]]]:
    """Union of two general_sent maps ({run_id: [{"text", "ts", "restored"?}]}), without duplicate entries."""
    merged: dict[str, list[dict[str, Any]]] = {}
    for source in (stored, incoming):
        if not isinstance(source, dict):
            continue
        for key, entries in source.items():
            bucket = merged.setdefault(str(key), [])
            seen = {(e.get("text"), e.get("ts")) for e in bucket}
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict) or not str(entry.get("text") or "").strip():
                    continue
                mark = (entry.get("text"), entry.get("ts"))
                if mark not in seen:
                    seen.add(mark)
                    bucket.append(dict(entry))
    return {k: v for k, v in merged.items() if v}


_FEEDBACK_LINE_RE = re.compile(r"^- (.+?) \(ID (\w+)\)", re.M)


def restore_general_feedback() -> dict[str, int]:
    """One-time, repeat-safe restore of general round comments typed before they were stored.

    Reads the user's "Experiment feedback ... General comments:" chat messages and files each comment under the
    run id of the images it was about, only when every listed image is in the experiment history under one and
    the same run id. Chat history is never changed; sessions.json is backed up once before the first write."""
    from backend.experiments import load_history
    images: dict[tuple[str, str], dict[str, Any]] = {}
    for group in load_history().get("groups") or []:
        for img in group.get("images") or []:
            images[(str(img.get("image_id") or ""), str(img.get("filename") or ""))] = img
    restored = present = 0
    skipped: list[str] = []
    with _lock:
        data = _load_unlocked()
        for session in data["sessions"]:
            texts: list[str] = []
            for field, body in (("history", "content"), ("messages", "text")):
                for msg in session.get(field) or []:
                    text = str(msg.get(body) or "") if isinstance(msg, dict) and msg.get("role") == "user" else ""
                    if text.startswith("Experiment feedback") and re.search(r"\bRound \d+", text) and "\nGeneral comments:" in text:
                        texts.append(text.strip())
            seen: set[tuple[str, str]] = set()
            for text in texts:
                head, comment = text.split("\nGeneral comments:", 1)
                comment = comment.strip()
                listed = _FEEDBACK_LINE_RE.findall(head)
                mark = (str(listed), comment[:200])
                if not comment or mark in seen:
                    continue
                seen.add(mark)
                found = [images.get((iid, name)) for name, iid in listed]
                runs = {str((i or {}).get("run_id") or "").strip() for i in found}
                if not listed or None in found or len(runs) != 1 or "" in runs:
                    skipped.append(f"{session['id']}: {len(listed)} image(s), {found.count(None)} not in the experiment history, run ids {sorted(runs)}")
                    continue
                run_id = runs.pop()
                state = session.get("experiment_state")
                state = state if isinstance(state, dict) else {}
                sent = state.get("general_sent") if isinstance(state.get("general_sent"), dict) else {}
                bucket = list(sent.get(run_id) or [])
                if any(str(e.get("text") or "").strip() == comment for e in bucket if isinstance(e, dict)):
                    present += 1
                    continue
                # The chat keeps no send time: use the time of the round's last picture (file name and day folder).
                stamps = []
                for img in found:
                    try:
                        stamps.append(time.mktime(time.strptime(f"{img['date']} {str(img['filename'])[:6]}", "%Y-%m-%d %H%M%S")))
                    except (KeyError, ValueError, OverflowError):
                        pass
                bucket.append({"text": comment, "ts": float(max(stamps)) if stamps else float(session.get("created_at") or 0.0), "restored": True})
                state["general_sent"] = {**sent, run_id: bucket}
                session["experiment_state"] = state
                restored += 1
        if restored:
            path = data_file(SESSIONS_FILE)
            backup = path.with_name(path.name + ".before_feedback_restore")
            if path.exists() and not backup.exists():
                shutil.copy2(path, backup)
            _save_unlocked(data)
    logger.info("[Sessions] General feedback restore: restored %d, already stored %d, skipped %d%s.",
                restored, present, len(skipped), (" (" + "; ".join(skipped) + ")") if skipped else "")
    return {"restored": restored, "present": present, "skipped": len(skipped)}


def known_session_ids() -> tuple[set[str], str]:
    """(every saved chat session id, the saved active one)."""
    with _lock:
        data = _load_unlocked()
        return {s["id"] for s in data["sessions"]}, data["active_id"]


_ai_cfg_cache: tuple[tuple, dict[str, str]] = (("", 0, 0), {})


def session_ai_config_id(session_id: str) -> str:
    """The AI configuration id saved on one chat session ('' if none). Read often, so it is
    re-read only when sessions.json changed on disk."""
    global _ai_cfg_cache
    path = data_file(SESSIONS_FILE)
    try:
        with _lock:
            st = path.stat()
            key = (str(path), st.st_mtime_ns, st.st_size)
            if _ai_cfg_cache[0] != key:
                raw = json.loads(path.read_text(encoding="utf-8"))
                found = {}
                for s in raw.get("sessions") or []:
                    meta = s.get("chat_meta") if isinstance(s, dict) else None
                    if isinstance(meta, dict) and meta.get("ai_config_id"):
                        found[str(s.get("id"))] = str(meta["ai_config_id"])
                _ai_cfg_cache = (key, found)
            return _ai_cfg_cache[1].get(session_id, "")
    except (OSError, ValueError, AttributeError) as exc:
        if path.exists():
            logger.warning("[Sessions] Could not read the AI configuration of session '%s' (%s).", session_id, exc)
        return ""


def _apply_patch(found: dict[str, Any], req: "SessionPatchRequest") -> None:
    """Apply a save request to one session (caller holds the lock)."""
    if req.title is not None:
        clean_title = req.title.strip()[:120]
        if clean_title:
            found["title"] = clean_title
    if req.named_by_ai is not None:
        found["named_by_ai"] = bool(req.named_by_ai)
    if req.is_experiment is not None:
        found["is_experiment"] = bool(req.is_experiment)
    if req.thumbs is not None:
        found["thumbs"] = [str(u) for u in req.thumbs if u][:8]
    if req.add_thumbs is not None:
        stored = found.get("added_thumbs")
        merged: dict[tuple[str, str], str] = {}
        for u in [*req.add_thumbs, *(stored if isinstance(stored, list) else [])]:   # new ones first
            if isinstance(u, str) and u:
                merged.setdefault(_thumb_key(u), u)
        found["added_thumbs"] = list(merged.values())[:MAX_ADDED_THUMBS]
    if req.image_count is not None:
        found["image_count"] = max(0, int(req.image_count))
    if req.cost_usd is not None:
        found["cost_usd"] = max(0.0, float(req.cost_usd))
    if req.messages is not None:
        found["messages"] = list(req.messages)[-MAX_MESSAGES:]
        found["messages_count"] = len(found["messages"])
    if req.messages_count is not None:
        found["messages_count"] = max(0, int(req.messages_count))
    if req.experiment_state is not None:
        state = dict(req.experiment_state)
        # GENERAL FEEDBACK is append-only: a save without it (or with an older copy) must never wipe what is stored.
        sent = _merge_general_sent((found.get("experiment_state") or {}).get("general_sent"), state.get("general_sent"))
        if sent:
            state["general_sent"] = sent
        found["experiment_state"] = state
    if req.history is not None:
        hist: list[dict[str, Any]] = []
        for h in list(req.history)[-MAX_HISTORY:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant"):
                entry = {"role": h["role"], "content": str(h.get("content") or "")[:MAX_HISTORY_CHARS]}
                if h.get("mid"):  # ties the entry to its chat message (Revert button)
                    entry["mid"] = str(h["mid"])[:80]
                hist.append(entry)
        found["history"] = hist
    if req.transcript is not None:
        found["transcript"] = [str(t)[:MAX_HISTORY_CHARS] for t in list(req.transcript)[-MAX_TRANSCRIPT:]]
    if req.chat_html is not None:
        found["chat_html"] = str(req.chat_html)[:MAX_CHAT_HTML]
    if req.inline_images is not None:
        found["inline_images"] = [dict(x) for x in list(req.inline_images)[-MAX_INLINE_IMAGES:] if isinstance(x, dict)]
    if req.outputs is not None:
        found["outputs"] = [dict(x) for x in list(req.outputs)[-MAX_OUTPUTS:] if isinstance(x, dict)]
    if req.outputs_deleted is not None:
        found["outputs_deleted"] = [str(n)[:200] for n in list(req.outputs_deleted)[-2000:] if n]
    if req.chat_meta is not None:
        found["chat_meta"] = dict(req.chat_meta)
    if req.pinned is not None:
        found["pinned"] = bool(req.pinned)
        if req.pinned:
            found["archived"] = False
    if req.archived is not None:
        found["archived"] = bool(req.archived)
        if req.archived:
            found["pinned"] = False
    sent_fields = {name for name, value in req if value is not None}
    if not sent_fields or sent_fields - _QUIET_PATCH_FIELDS:
        found["updated_at"] = time.time()


def _group_label(ts: float, now_dt: datetime) -> str:
    try:
        dt = datetime.fromtimestamp(ts)
    except Exception:
        return "Earlier"
    days_ago = (now_dt.date() - dt.date()).days
    if days_ago <= 0:
        return "Tonight"
    if days_ago == 1:
        return "Yesterday"
    if days_ago < 30:
        return f"{dt.strftime('%b')} {dt.day}"
    return "Earlier"


def _grouped_sessions(sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now_dt = datetime.now()
    ordered = sorted(sessions, key=lambda s: float(s.get("created_at") or s.get("updated_at") or 0), reverse=True)
    groups: list[dict[str, Any]] = []
    by_label: dict[str, list[dict[str, Any]]] = {}
    for raw in ordered:
        pub = _public_session(raw)
        lbl = _group_label(pub["created_at"], now_dt)
        if lbl not in by_label:
            by_label[lbl] = []
            groups.append({"label": lbl, "sessions": by_label[lbl]})
        by_label[lbl].append(pub)
    return groups


def _smart_title_from_prompt(prompt: str, is_experiment: bool = False) -> str:
    text = re.sub(r"\s+", " ", str(prompt or "")).strip()
    if not text:
        return "Experiment round" if is_experiment else "Untitled scene"

    # Keep first clause/sentence if prompt is long
    first_chunk = re.split(r"[\n.;!?]+", text)[0].strip() or text
    cleaned = _LEAD_FILLER_RE.sub("", first_chunk).strip()
    cleaned = _TAIL_COUNT_RE.sub("", cleaned).strip()
    if not cleaned:
        cleaned = first_chunk

    # Strip leading pronouns like "her," or "a woman" when followed by a stronger phrase
    cleaned = re.sub(r"^(?:her|him|she|he|they)\s*,\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"[:,;]+", " ", cleaned)
    raw_words = [w.strip("\"'()[]{}") for w in cleaned.split()]
    raw_words = [w for w in raw_words if w and not re.fullmatch(r"[\d.,:×x]+", w)]

    if not raw_words:
        return "Experiment round" if is_experiment else "Untitled scene"

    # Pick up to 5 words, avoiding trailing dangling articles/prepositions
    words = raw_words[:5]
    while len(words) > 2 and words[-1].lower() in _LOWER_WORDS:
        words.pop()

    formatted: list[str] = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if lw == "lora":
            formatted.append("LoRA")
        elif lw == "loras":
            formatted.append("LoRAs")
        elif lw in _PRESERVE_UPPER:
            formatted.append(w.upper())
        elif idx > 0 and lw in _LOWER_WORDS:
            formatted.append(lw)
        else:
            formatted.append(w[0].upper() + w[1:] if len(w) > 1 else w.upper())

    title = " ".join(formatted).strip()
    if is_experiment and "test" not in title.lower() and "experiment" not in title.lower() and len(formatted) < 5:
        title = f"{title} test"
    return title[:60] or ("Experiment round" if is_experiment else "Untitled scene")


@router.get("")
def list_sessions() -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        ordered = sorted(data["sessions"], key=lambda s: float(s.get("created_at") or s.get("updated_at") or 0), reverse=True)
        public = [_public_session(s) for s in ordered]
        global _last_hidden_logged
        hidden = sum(1 for p in public if p["empty"] and p["id"] != data["active_id"])
        if hidden != _last_hidden_logged:
            logger.info("[Sessions] %d empty session(s) of %d are hidden from the list (kept on disk).", hidden, len(public))
            _last_hidden_logged = hidden
        return {
            "ok": True,
            "active_id": data["active_id"],
            "sessions": public,
            "groups": _grouped_sessions(data["sessions"]),
        }


@router.get("/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        found = next((s for s in data["sessions"] if s["id"] == session_id), None)
        if not found:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        return {"ok": True, "session": _full_session(found)}


@router.post("")
async def create_session(req: SessionCreateRequest) -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        created = _new_session(title=req.title, is_experiment=req.is_experiment)
        if req.like is not None:
            source = next((s for s in data["sessions"] if s["id"] == req.like), None)
            if not source:
                raise HTTPException(status_code=404, detail=f"Session '{req.like}' was not found.")
            meta = source.get("chat_meta")
            if isinstance(meta, dict) and meta.get("ai_config_id"):
                created["chat_meta"] = {"ai_config_id": str(meta["ai_config_id"])}
        spare = [s for s in data["sessions"]
                 if bool(s.get("is_experiment", False)) == created["is_experiment"] and _is_empty_session(s)]
        reused = bool(spare)
        if reused:
            # An unused empty session of this kind becomes the "new" one: same id, everything else fresh.
            old = max(spare, key=lambda s: float(s.get("created_at") or s.get("updated_at") or 0))
            created["id"] = old["id"]
            data["sessions"] = [s for s in data["sessions"] if s is not old]
        data["sessions"].insert(0, created)
        data["active_id"] = created["id"]
        _save_unlocked(data)
        logger.info("[Sessions] %s session '%s' (%s, experiment=%s).",
                    "Reused unused empty" if reused else "Created", created["title"], created["id"], created["is_experiment"])
        active_id = data["active_id"]
        pub_session = _public_session(created)
        if req.like is not None:
            pub_session["chat_meta"] = dict(created["chat_meta"])
    try:
        import asyncio
        from backend.ai_engines import router as _ai_router
        t = (_ai_router.active_config().get("thinking") or {})
        if (t.get("engine") or "") == "gemini_web":
            from backend.nano_banana_browser import prepare_session
            mode = t.get("model") or ""
            if mode == "nano-banana":
                mode = ""
            asyncio.create_task(prepare_session(model_mode=mode or None, new_chat=True))
    except Exception as exc:
        logger.warning("[Sessions] Could not schedule Nano Banana prepare: %s", exc)
    return {"ok": True, "active_id": active_id, "session": pub_session, "reused": reused}


@router.post("/{session_id}/activate")
def activate_session(session_id: str) -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        found = next((s for s in data["sessions"] if s["id"] == session_id), None)
        if not found:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        data["active_id"] = session_id
        _save_unlocked(data)
        logger.info("[Sessions] Activated session '%s' (%s).", found.get("title"), session_id)
        return {"ok": True, "active_id": session_id, "session": _full_session(found)}


@router.patch("/{session_id}")
def patch_session(session_id: str, req: SessionPatchRequest) -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        found = next((s for s in data["sessions"] if s["id"] == session_id), None)
        if not found:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        before = _clean_thumbs_and_count(found)[1] if req.add_thumbs is not None else 0
        _apply_patch(found, req)
        _save_unlocked(data)
        added_new = None
        if req.add_thumbs is not None:
            added_new = max(0, _clean_thumbs_and_count(found)[1] - before)
            logger.info("[Sessions] Gallery pictures for session %s: %d sent, %d new to it.",
                        session_id, len(req.add_thumbs), added_new)
        logger.info(
            "[Sessions] Saved session %s: %d chat line(s), %d AI-memory entr(ies), %d output record(s), %d chars of rendered chat.",
            session_id, len(found.get("messages") or []), len(found.get("history") or []),
            len(found.get("outputs") or []), len(found.get("chat_html") or ""),
        )
        reply = {"ok": True, "session": _public_session(found)}
        if added_new is not None:
            reply["added_new"] = added_new
        return reply


@router.post("/{session_id}/save")
def save_session_beacon(session_id: str, req: SessionPatchRequest) -> dict[str, Any]:
    """Same as PATCH, but reachable by navigator.sendBeacon (which can only POST) so the
    window closing or the page reloading never loses the last reply."""
    return patch_session(session_id, req)


_COPY_SUFFIX_RE = re.compile(r"(?:\s*\(copy(?: \d+)?\))+$")
# Attributes in the saved chat that tie a card to a waiting approval or to the session it was made in.
_LIVE_HTML_ATTR_RE = re.compile(r"""\sdata-(?:approval-id|ses)=(?:"[^"<>]*"|'[^'<>]*')""")
_FINISHED_OUTPUT = (None, "", "done", "failed", "error", "cancelled")


def _copy_title(title: str, taken: set[str]) -> str:
    """'<title> (copy)', then '(copy 2)' and so on, within 120 characters."""
    base = _COPY_SUFFIX_RE.sub("", title).strip() or "New session"
    number = 1
    while True:
        suffix = " (copy)" if number == 1 else f" (copy {number})"
        candidate = base[:120 - len(suffix)].rstrip() + suffix
        if candidate not in taken:
            return candidate
        number += 1


def _find_unlocked(data: dict[str, Any], session_id: str) -> dict[str, Any]:
    found = next((s for s in data["sessions"] if s["id"] == session_id), None)
    if not found:
        raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
    return found


@router.post("/{session_id}/duplicate")
def duplicate_session(session_id: str) -> dict[str, Any]:
    """A new saved session with this one's chat and finished pictures. Nothing live is copied
    (conversation, pod cards, unfinished jobs, waiting approvals) and no file is touched."""
    with _lock:
        data = _load_unlocked()
        found = _find_unlocked(data, session_id)
        dup = copy.deepcopy(found)
        now = time.time()
        dup.pop("last_error", None)
        dup.update(id=_new_session()["id"], created_at=now, updated_at=now, pinned=False, archived=False, cost_usd=0.0,
                   title=_copy_title(str(found.get("title") or "New session"),
                                     {str(s.get("title") or "") for s in data["sessions"]}))
        # Finished results only. Their run id stays: experiment rounds and general comments are grouped by it.
        outputs = []
        for record in dup.get("outputs") or []:
            if isinstance(record, dict) and record.get("kind") != "pod" and record.get("status") in _FINISHED_OUTPUT:
                record.pop("pod_k", None)
                record.pop("pod_id", None)
                outputs.append(record)
        dup["outputs"] = outputs
        meta = dup.get("chat_meta")
        meta = meta if isinstance(meta, dict) else {}
        meta.pop("conversation_id", None)
        meta.pop("cost_total", None)   # the copy has spent nothing
        dup["chat_meta"] = meta
        dup["chat_html"] = _LIVE_HTML_ATTR_RE.sub("", str(dup.get("chat_html") or ""))
        data["sessions"].insert(0, dup)
        _save_unlocked(data)
        logger.info("[Sessions] Duplicated session %s as %s ('%s'): %d of %d output record(s) copied.",
                    session_id, dup["id"], dup["title"], len(outputs), len(found.get("outputs") or []))
        return {"ok": True, "session": _public_session(dup)}


@router.post("/{session_id}/clear-chat")
def clear_session_chat(session_id: str) -> dict[str, Any]:
    """Empty one session's chat. Title, pictures, results, ratings, cost and AI setup stay."""
    with _lock:
        data = _load_unlocked()
        found = _find_unlocked(data, session_id)
        lines = len(found.get("messages") or [])
        found.update(messages=[], messages_count=0, history=[], transcript=[], chat_html="")
        meta = found.get("chat_meta")
        meta = dict(meta) if isinstance(meta, dict) else {}
        meta.pop("conversation_id", None)
        meta.pop("context_tokens", None)   # the AI's memory of this chat is empty now
        found["chat_meta"] = meta
        found["updated_at"] = time.time()
        _save_unlocked(data)
        logger.info("[Sessions] Cleared the chat of session %s (%d chat line(s) removed); pictures and results kept.",
                    session_id, lines)
        return {"ok": True, "session": _public_session(found)}


_TITLE_PROMPT = (
    "Give a 2 to 5 word evocative title for an image-making session that begins with the request below. "
    "Reply with ONLY the title: no quotes, no trailing punctuation, no explanation.\n\nRequest: "
)


def _clean_ai_title(raw: str) -> str:
    """Turn the AI's reply into a safe short title, or '' when it is unusable."""
    text = str(raw or "").strip().splitlines()[0].strip() if str(raw or "").strip() else ""
    text = re.sub(r"^(?:title\s*[:\-]\s*)", "", text, flags=re.IGNORECASE)
    text = text.strip(" \t\"'`*#_.,;:!?()[]{}")
    text = re.sub(r"\s+", " ", text)
    words = text.split(" ") if text else []
    if not (1 <= len(words) <= 7) or len(text) > 60:
        return ""
    return text


async def _ai_title(prompt: str) -> str:
    """Ask the ACTIVE AI configuration (OpenRouter or a subscription engine) for a short title.

    Returns '' on any error so the caller falls back to the instant heuristic title."""
    try:
        from backend import assistant as _assistant
        from backend.ai_engines import router as _router

        if ((_router.active_config().get("thinking") or {}).get("engine") or "") == "gemini_web":
            return ""

        key = _assistant._openrouter_api_key()
        if not key and _router.needs_openrouter_key():
            logger.info("[Sessions] AI naming skipped: no OpenRouter key and the active configuration needs one.")
            return ""
        payload = {
            "model": _assistant.get_active_model(),
            "messages": [
                {"role": "system", "content": "You name image-making sessions with short, evocative titles."},
                {"role": "user", "content": _TITLE_PROMPT + str(prompt or "")[:600]},
            ],
            "temperature": 0.7,
            "max_tokens": 200,
        }
        async def _call() -> str:
            async with _router.make_client(25.0) as client:
                resp = await client.post(_assistant.OPENROUTER_URL, json=payload, headers={"Authorization": f"Bearer {key}"})
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
            data = resp.json()
            return str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        raw = await asyncio.wait_for(_call(), timeout=30)
        title = _clean_ai_title(raw)
        cfg = _router.active_config()
        logger.info("[Sessions] AI naming via configuration '%s' (%s): reply %r -> title %r.",
                    cfg.get("name"), (cfg.get("thinking") or {}).get("engine"), str(raw)[:80], title)
        return title
    except Exception as exc:
        logger.warning("[Sessions] AI naming failed (%s); using the instant heuristic title instead.", exc)
        return ""


@router.post("/{session_id}/autoname")
async def autoname_session(session_id: str, req: SessionAutonameRequest) -> dict[str, Any]:
    with _lock:
        data = _load_unlocked()
        found = next((s for s in data["sessions"] if s["id"] == session_id), None)
        if not found:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        is_exp = bool(found.get("is_experiment"))
    # The AI call happens OUTSIDE the lock so other saves are never blocked by a slow reply.
    with session_ctx.use(session_id):
        title = await _ai_title(req.prompt)
    source = "ai"
    if not title:
        title = _smart_title_from_prompt(req.prompt, is_experiment=is_exp)
        source = "heuristic"
    with _lock:
        data = _load_unlocked()
        found = next((s for s in data["sessions"] if s["id"] == session_id), None)
        if not found:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        # Do not overwrite a title the user typed while the AI was thinking.
        if found.get("named_by_ai") or str(found.get("title") or "") in ("New session", "New experiment", ""):
            found["title"] = title
            found["named_by_ai"] = True
            found["updated_at"] = time.time()
            _save_unlocked(data)
        logger.info("[Sessions] Auto-named session %s -> '%s' (%s).", session_id, found["title"], source)
        return {"ok": True, "title": found["title"], "source": source, "session": _public_session(found)}


_delete_locks: dict[str, asyncio.Lock] = {}   # one delete of a session at a time


def _busy_refusal(session_id: str) -> HTTPException | None:
    """The 409 for a session that still has a pod or unfinished jobs, else None."""
    from backend import main
    from backend.generation_queue import generation_queue
    pod, jobs = main.session_pod_info(session_id), generation_queue.unfinished_count(session_id)
    if not pod and not jobs:
        return None
    return HTTPException(status_code=409, detail={"code": "session_busy", "pod": pod, "jobs": jobs})


@router.delete("/{session_id}")
async def delete_session(session_id: str, confirm: bool = False) -> dict[str, Any]:
    async with _delete_locks.setdefault(session_id, asyncio.Lock()):
        if session_id not in known_session_ids()[0]:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        from backend import main   # lazy: main imports this module
        from backend.runpod_manager import pod_managers
        if not confirm and (refusal := _busy_refusal(session_id)):
            raise refusal
        # Without confirm nothing is busy: this only stops an agent reply that is still running.
        if confirm or any(not t.done() for t in main._reply_tasks.get(session_id, ())):
            problem = await main.release_session(session_id, "the chat session is being deleted")
            if problem:
                raise HTTPException(status_code=502, detail=problem)
        # A pod or job may have appeared meanwhile. No await from here to the end.
        if refusal := _busy_refusal(session_id):
            if not confirm:
                raise refusal
            raise HTTPException(status_code=502, detail="Something new started in this chat while it was being "
                                                        "deleted, so it was kept. Try again.")
        try:
            pod_managers.drop(session_id)
        except RuntimeError as exc:
            logger.warning("[Sessions] Session %s kept: %s", session_id, exc)
            raise HTTPException(status_code=502, detail="This chat still has a pod, so it was kept. "
                                                        "Check the RunPod console, then try again.")
    with _lock:
        data = _load_unlocked()
        before = len(data["sessions"])
        data["sessions"] = [s for s in data["sessions"] if s["id"] != session_id]
        if len(data["sessions"]) == before:
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' was not found.")
        visible = [s for s in data["sessions"] if not s.get("archived")]   # an archived one is never opened by itself
        if not data["sessions"] or (data["active_id"] == session_id and not visible):
            fresh = _new_session("New session", False)
            data["sessions"].insert(0, fresh)
            data["active_id"] = fresh["id"]
        elif data["active_id"] == session_id:
            ordered = sorted(visible, key=lambda s: float(s.get("created_at") or s.get("updated_at") or 0), reverse=True)
            data["active_id"] = ordered[0]["id"]
        _save_unlocked(data)
        session_ctx.drop_session(session_id)
        logger.info("[Sessions] Deleted session %s; active session is now %s.", session_id, data["active_id"])
        return {"ok": True, "active_id": data["active_id"]}

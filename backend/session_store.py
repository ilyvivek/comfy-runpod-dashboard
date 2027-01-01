"""Where the chat sessions live on disk, and the one in-memory copy of them.

Layout: a folder `sessions` beside sessions.json holding
  index.json        order + the light fields of every session (its presence = the move is complete)
  index.bak.json    the index before the last change
  active.json       only the id of the open session
  chat_<id>.json    the heavy content of one session

RULES. The caller holds sessions_api's lock around open() and save(). A session dict held here is
never changed in place: a save swaps in a new object, so a reader may keep using the old one.
Memory is updated only after the matching file write succeeded, so it never differs from disk.
`snapshot` is replaced as a whole and may be read without the lock.

sessions.json (the old single file) is read once for the move and never written again, except
when the move fails: then the app keeps working from it, exactly as before.

All log lines use the [Sessions] prefix in plain English.
"""
from __future__ import annotations

import filecmp
import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("Sessions")

FOLDER_NAME = "sessions"
INDEX, INDEX_BAK, INDEX_PENDING, ACTIVE = "index.json", "index.bak.json", "index.pending.json", "active.json"
HEAVY_FIELDS = frozenset({
    "messages", "history", "transcript", "chat_html", "inline_images", "outputs", "outputs_deleted",
    "experiment_state", "thumbs", "added_thumbs", "chat_meta",
})
DAMAGED_FLAG = "storage_damaged"   # the saved content was lost: never treat the session as empty
_SAFE_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")


def clone(value: Any) -> Any:
    """A private copy of JSON-shaped data (much faster than copy.deepcopy)."""
    if isinstance(value, dict):
        return {k: clone(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clone(v) for v in value]
    return value


def _light(s: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in s.items() if k not in HEAVY_FIELDS}


def _heavy(s: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in s.items() if k in HEAVY_FIELDS}


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def _stamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def write_text_safely(path: Path, text: str) -> None:
    """Temp file, flush to disk, then one rename: never a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))


def _write_json(path: Path, value: Any) -> None:
    write_text_safely(path, json.dumps(value, separators=(",", ":")))


def _read_json(path: Path) -> Any:
    """Parsed content, with retries (a scanner may hold the file). Raises OSError or ValueError."""
    for attempt, delay in enumerate((0.08, 0.16, 0.32)):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            logger.warning("[Sessions] Read attempt %d/3 failed for %s (%s: %s)", attempt + 1, path, type(exc).__name__, exc)
            if attempt == 2:
                raise
            time.sleep(delay)


def _set_aside(path: Path) -> Path:
    target = path.with_name(f"{path.name}.damaged_{_stamp()}")
    os.replace(path, target)
    return target


class SessionStore:
    def __init__(self, legacy_path: Path) -> None:
        self.legacy_path = legacy_path
        self.key = str(legacy_path)
        self.folder = legacy_path.parent / FOLDER_NAME
        self.legacy = False                  # True: the move failed, sessions.json is still the store
        self.sessions: list[dict[str, Any]] = []
        self.active = ""
        self.snapshot: tuple[frozenset, str, dict[str, str]] = (frozenset(), "", {})
        self._index_lights: list[dict[str, Any]] | None = None   # what index.json holds now
        self._moved_from: dict[str, Any] = {}
        self._unreadable: set[str] = set()   # files to keep a copy of before writing over them

    def chat_file(self, session_id: str) -> Path:
        name = session_id if _SAFE_ID_RE.fullmatch(session_id) else "x" + hashlib.sha1(session_id.encode("utf-8", "replace")).hexdigest()
        return self.folder / f"chat_{name}.json"

    def publish(self) -> None:
        configs = {}
        for s in self.sessions:
            meta = s.get("chat_meta")
            if isinstance(meta, dict) and meta.get("ai_config_id"):
                configs[str(s["id"])] = str(meta["ai_config_id"])
        self.snapshot = (frozenset(s["id"] for s in self.sessions), self.active, configs)

    # ---- loading ----
    def open(self) -> None:
        index = self._read_index()
        if index is not None:
            self._load_folder(index)
        else:
            self._move_from_legacy()
        self.publish()

    def _read_index(self) -> dict[str, Any] | None:
        damaged = False
        for path in (self.folder / INDEX, self.folder / INDEX_BAK):
            if not path.exists():
                continue
            try:
                raw = _read_json(path)
            except ValueError as exc:
                raw = None
                logger.error("[Sessions] %s cannot be parsed (%s).", path, exc)
            if isinstance(raw, dict) and raw.get("complete") is True and isinstance(raw.get("sessions"), list):
                if path.name != INDEX:
                    logger.error("[Sessions] Using %s instead of %s (missing or damaged).", path.name, INDEX)
                    if damaged:   # or the next save would copy it over the good index.bak.json
                        _set_aside(self.folder / INDEX)
                return raw
            damaged = True
            logger.error("[Sessions] %s is damaged: expected a complete session index, found %s.", path, type(raw).__name__)
        if damaged:
            aside = self.folder.with_name(f"{FOLDER_NAME}.damaged_{_stamp()}")
            os.replace(self.folder, aside)
            logger.error("[Sessions] No usable session index. The folder was kept as %s; moving again from %s "
                         "(changes made since the first move are only in that folder).", aside, self.legacy_path.name)
        return None

    def _load_folder(self, index: dict[str, Any]) -> None:
        self._moved_from = index.get("moved_from") or {}
        self._index_lights = [s for s in index["sessions"] if isinstance(s, dict) and s.get("id")]
        self.sessions = [self._load_one(light) for light in self._index_lights]
        try:
            self.active = str(_read_json(self.folder / ACTIVE).get("active_id") or "")
        except (OSError, ValueError, AttributeError) as exc:
            logger.warning("[Sessions] Could not read which session was open (%s).", exc)
        try:
            st = self.legacy_path.stat()
            if self._moved_from and (st.st_size, st.st_mtime_ns) != (self._moved_from.get("size"), self._moved_from.get("mtime_ns")):
                logger.warning("[Sessions] %s changed after the move (expected %s bytes, found %s); it is NOT read again. "
                               "An older app version may have written it.", self.legacy_path.name,
                               self._moved_from.get("size"), st.st_size)
        except OSError:
            pass
        logger.info("[Sessions] Loaded %d session(s) from %s.", len(self.sessions), self.folder)

    def _load_one(self, light: dict[str, Any]) -> dict[str, Any]:
        sid = str(light["id"])
        path = self.chat_file(sid)
        expected = (f"index expects {light.get('messages_count', 0)} chat line(s), "
                    f"{light.get('image_count', 0)} picture(s)")
        try:
            heavy = _read_json(path)
            if not isinstance(heavy, dict):
                raise ValueError(f"expected an object, found {type(heavy).__name__}")
            return {**light, **heavy}
        except FileNotFoundError:
            logger.error("[Sessions] Session %s: expected content file %s, found none (%s). Kept in the list.", sid, path.name, expected)
        except ValueError as exc:
            try:
                kept = _set_aside(path).name
            except OSError:
                self._unreadable.add(sid)
                kept = path.name
            logger.error("[Sessions] Session %s: content file %s is damaged (%s; %s). Kept as %s.", sid, path.name, exc, expected, kept)
        except OSError as exc:
            self._unreadable.add(sid)
            logger.error("[Sessions] Session %s: content file %s cannot be read (%s; %s). It is copied aside before any save.",
                         sid, path.name, exc, expected)
        return {**light, DAMAGED_FLAG: True}

    # ---- one-time move from sessions.json ----
    def _read_legacy(self) -> dict[str, Any] | None:
        path = self.legacy_path
        try:
            raw = _read_json(path)
        except FileNotFoundError:
            return None
        except ValueError as exc:
            # An OSError (locked file) is NOT caught: the next request tries again.
            backup = path.with_name(f"{path.name}.corrupt_{_stamp()}")
            try:
                shutil.copy2(path, backup)
                logger.error("[Sessions] Unreadable %s after 3 attempts (%s); backed up to %s before starting fresh.", path, exc, backup)
            except OSError as bak_exc:
                logger.error("[Sessions] Unreadable %s after 3 attempts (%s); backup to %s also failed (%s).", path, exc, backup, bak_exc)
            return None
        return raw if isinstance(raw, dict) and isinstance(raw.get("sessions"), list) else None

    def _backup_legacy(self) -> Path:
        path = self.legacy_path
        for old in path.parent.glob(path.name + ".bak_move_*"):
            if filecmp.cmp(old, path, shallow=False):
                return old
        backup = path.with_name(f"{path.name}.bak_move_{_stamp()}")
        shutil.copy2(path, backup)
        if not filecmp.cmp(backup, path, shallow=False):
            raise OSError(f"backup {backup.name} differs from {path.name}")
        return backup

    def _move_from_legacy(self) -> None:
        raw = self._read_legacy()
        sessions = [s for s in (raw or {}).get("sessions", []) if isinstance(s, dict) and s.get("id")]
        active = str((raw or {}).get("active_id") or "")
        if not sessions:
            return   # nothing to move; the first save creates the folder
        started = time.time()
        try:
            backup = self._backup_legacy()
            st = self.legacy_path.stat()
            moved_from = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
            for s in sessions:
                _write_json(self.chat_file(str(s["id"])), _heavy(s))
            _write_json(self.folder / ACTIVE, {"active_id": active})
            pending = self.folder / INDEX_PENDING
            lights = [_light(s) for s in sessions]
            _write_json(pending, {"version": 1, "complete": True, "moved_from": moved_from, "sessions": lights})
            # Read everything back and compare with the original before calling the move done.
            back = [{**light, **_read_json(self.chat_file(str(light["id"])))} for light in _read_json(pending)["sessions"]]
            if len(back) != len(sessions):
                raise ValueError(f"expected {len(sessions)} sessions, found {len(back)}")
            wrong = [str(a["id"]) for a, b in zip(sessions, back) if _canon(a) != _canon(b)]
            if wrong:
                raise ValueError(f"{len(wrong)} session(s) read back differently, first: {wrong[0]}")
            if _read_json(self.folder / ACTIVE).get("active_id") != active:
                raise ValueError("the open session id read back differently")
            os.replace(pending, self.folder / INDEX)   # the completion marker
        except Exception as exc:
            logger.error("[Sessions] MOVING THE SESSIONS INTO %s FAILED (%s: %s). Nothing is lost: the app keeps using %s.",
                         self.folder, type(exc).__name__, exc, self.legacy_path.name)
            self.legacy = True
            self.sessions, self.active = sessions, active
            return
        self.sessions, self.active = back, active
        self._index_lights, self._moved_from = lights, moved_from
        logger.info("[Sessions] Moved %d session(s) from %s (%d bytes, backup %s) into %s in %.1f s; all read back identical.",
                    len(back), self.legacy_path.name, moved_from["size"], backup.name, self.folder, time.time() - started)

    def dump(self) -> dict[str, Any]:
        """Everything as saved now, in the old single-file shape (read-only use)."""
        return {"version": 1, "active_id": self.active, "sessions": self.sessions}

    # ---- saving ----
    def save(self, data: dict[str, Any], changed: set[str] | None = None) -> None:
        """Store `data`. With `changed`, only those sessions (and new ones) are looked at; without it,
        every session is compared by content. Sessions missing from `data` are deleted."""
        old = {s["id"]: s for s in self.sessions}
        result: list[dict[str, Any]] = []
        dirty: list[dict[str, Any]] = []   # sessions whose content file must be written
        for s in data["sessions"]:
            before = old.get(s["id"])
            if before is not None and (s is before or (changed is not None and s["id"] not in changed) or s == before):
                result.append(before)
                continue
            new = clone(s)
            result.append(new)
            if before is None or _heavy(new) != _heavy(before):
                dirty.append(new)
        active = str(data.get("active_id") or "")

        if self.legacy:
            if active == self.active and len(result) == len(self.sessions) and all(a is b for a, b in zip(result, self.sessions)):
                return
            write_text_safely(self.legacy_path, json.dumps({"version": 1, "active_id": active, "sessions": result}, indent=1))
            self.sessions, self.active = result, active
            self.publish()
            return

        try:
            for new in dirty:   # content before index
                sid = str(new["id"])
                path = self.chat_file(sid)
                if sid in self._unreadable and path.exists():
                    shutil.copy2(path, path.with_name(f"{path.name}.damaged_{_stamp()}"))
                _write_json(path, _heavy(new))
                self._unreadable.discard(sid)
                before = old.get(new["id"])
                if before is not None:
                    written = {**_light(before), **_heavy(new)}
                    self.sessions = [written if s is before else s for s in self.sessions]
            lights = [_light(s) for s in result]
            if lights != self._index_lights:
                path = self.folder / INDEX
                if path.exists():
                    try:
                        shutil.copy2(path, self.folder / INDEX_BAK)
                    except OSError as exc:
                        logger.warning("[Sessions] Could not keep a copy of the session index (%s).", exc)
                _write_json(path, {"version": 1, "complete": True, "moved_from": self._moved_from, "sessions": lights})
                self._index_lights = lights
            self.sessions = result
            if active != self.active or not (self.folder / ACTIVE).exists():
                _write_json(self.folder / ACTIVE, {"active_id": active})
                self.active = active
            for sid in set(old) - {s["id"] for s in result}:   # only after the index no longer lists it
                try:
                    self.chat_file(str(sid)).unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("[Sessions] Could not remove the file of deleted session %s (%s).", sid, exc)
        finally:
            self.publish()

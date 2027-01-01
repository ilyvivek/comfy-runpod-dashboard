"""Offline: how chat sessions are stored (the move from sessions.json, restart, damage, threads, delete).

Temp data folder, no network, no pod. dist/sessions.json is never written: pass a path to COPY it
into the temp folder for the move test (default: dist/sessions.json when it exists).
Run: venv/Scripts/python.exe scripts/test/offline_session_storage.py [path-to-sessions.json]
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

BASE = Path(tempfile.mkdtemp(prefix="crd_store_"))
TMP = BASE / "start"
TMP.mkdir()
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from backend import session_store, sessions_api as A             # noqa: E402

logging.disable(logging.CRITICAL)
FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


def use(name: str) -> Path:
    """A fresh data folder; forget what is in memory."""
    global TMP
    TMP = BASE / name
    TMP.mkdir(exist_ok=True)
    A._store = None
    return TMP


def restart() -> None:
    A._store = None


def canon(v) -> str:
    return json.dumps(v, sort_keys=True)


def everything() -> dict:
    with A._lock:
        return A._load_unlocked()


def legacy(folder: Path, sessions: list, active: str) -> bytes:
    (folder / "sessions.json").write_text(json.dumps({"version": 1, "active_id": active, "sessions": sessions}, indent=1),
                                          encoding="utf-8")
    return (folder / "sessions.json").read_bytes()


def sample(n: int = 4) -> list:
    out = []
    for i in range(n):
        s = A._new_session(f"Chat {i}")
        s.update(created_at=1000.0 + i, updated_at=1000.0 + i, messages=[{"role": "user", "text": f"hello {i} \u2014 é"}],
                 messages_count=1, chat_html=f"<div>{i}</div>" * 50, chat_meta={"ai_config_id": f"cfg{i}"},
                 experiment_state={"ratings": {"a": i}})
        out.append(s)
    return out


def files(folder: Path) -> dict:
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in (folder / "sessions").iterdir()}


def changed_files(before: dict, after: dict) -> set:
    return {n for n in set(before) | set(after) if before.get(n) != after.get(n)}


# ---- the move, on a copy of the real file ----
real = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "sessions.json"
if real.exists():
    d = use("real")
    shutil.copy2(real, d / "sessions.json")
    original = (d / "sessions.json").read_bytes()
    raw = json.loads(original)
    want = [s for s in raw["sessions"] if isinstance(s, dict) and s.get("id")]
    got = everything()
    check(len(got["sessions"]) == len(want), f"move keeps the count ({len(want)} vs {len(got['sessions'])})")
    check(canon(got["sessions"]) == canon(want), "move keeps the full content and order")
    check(got["active_id"] == raw.get("active_id"), "move keeps the open session")
    check((d / "sessions.json").read_bytes() == original, "sessions.json untouched")
    backups = list(d.glob("sessions.json.bak_move_*"))
    check(len(backups) == 1 and backups[0].read_bytes() == original, "dated backup made first")
    restart()
    again = everything()
    check(canon(again) == canon(got), "restart reloads the same")
    check(not A._store.legacy, "not in fallback")
    print(f"real copy: {len(want)} sessions, {len(original)} bytes")
else:
    print("no real sessions.json: real-copy move skipped")

# ---- interrupted move ----
d = use("interrupted")
base = sample()
original = legacy(d, base, base[1]["id"])
real_write = session_store._write_json
count = [0]


def dying(path, value):
    count[0] += 1
    if count[0] == 3:
        raise KeyboardInterrupt
    real_write(path, value)


session_store._write_json = dying
try:
    everything()
    check(False, "interrupt was raised")
except KeyboardInterrupt:
    pass
session_store._write_json = real_write
check(not (d / "sessions" / "index.json").exists(), "no completion marker after an interrupted move")
restart()
check(canon(everything()["sessions"]) == canon(base), "interrupted move restarts cleanly")
check((d / "sessions" / "index.json").exists() and len(list(d.glob("sessions.json.bak_move_*"))) == 1, "marker written, one backup")

# ---- a move that reads back differently falls back to sessions.json ----
d = use("mismatch")
base = sample(3)
base[2]["id"] = base[0]["id"]   # two sessions cannot share one file
original = legacy(d, base, base[1]["id"])
got = everything()
check(A._store.legacy and canon(got["sessions"]) == canon(base), "mismatch keeps working from sessions.json")
check(not (d / "sessions" / "index.json").exists() and (d / "sessions.json").read_bytes() == original, "no marker, original untouched")
A.patch_session(base[1]["id"], A.SessionPatchRequest(title="Kept"))
restart()
check(any(s["title"] == "Kept" for s in everything()["sessions"]), "fallback saves to sessions.json")

# ---- switching, saving, ids, AI configuration ----
d = use("small")
base = sample()
legacy(d, base, base[0]["id"])
ids = [s["id"] for s in base]
everything()
before = files(d)
A.activate_session(ids[2])
check(changed_files(before, files(d)) == {"active.json"}, f"switch writes only the tiny file: {changed_files(before, files(d))}")
before = files(d)
A.activate_session(ids[2])
check(not changed_files(before, files(d)), "switching to the open one writes nothing")
before = files(d)
A.save_session_beacon(ids[1], A.SessionPatchRequest(chat_html="<div>later</div>"))
check(changed_files(before, files(d)) == {f"chat_{ids[1]}.json", "index.json", "index.bak.json"},
      f"saving one chat writes its file and the index: {changed_files(before, files(d))}")
check(A.known_session_ids()[1] == ids[2], "saving another session keeps the open one")
before = files(d)
A.patch_session(ids[1], A.SessionPatchRequest(title="New title"))
check(changed_files(before, files(d)) == {"index.json", "index.bak.json"}, "a rename writes only the index")
before = files(d)
A.patch_session(ids[1], A.SessionPatchRequest(experiment_state={"ratings": {"a": 7}}))
check(f"chat_{ids[1]}.json" in changed_files(before, files(d)), "a same-length change is still saved")
restart()
check(A.get_session(ids[1])["session"]["experiment_state"] == {"ratings": {"a": 7}}, "and survives a restart")
check(A.known_session_ids() == (set(ids), ids[2]), "ids and open one from memory")
check(A.session_ai_config_id(ids[3]) == "cfg3" and A.session_ai_config_id("nope") == "", "AI configuration id")
with A._lock:   # a long write holds the lock: these must still answer
    answered = []
    t = threading.Thread(target=lambda: answered.append((A.known_session_ids(), A.session_ai_config_id(ids[0]))))
    t.start()
    t.join(2)
    check(bool(answered), "id lookups do not wait for the lock")

# replies and caller data are private copies
got = A.get_session(ids[0])["session"]
got["chat_meta"]["ai_config_id"] = "spoiled"
got["messages"][0]["text"] = "spoiled"
data = everything()
data["sessions"][0]["messages"][0]["text"] = "spoiled"
check("spoiled" not in canon(everything()) + canon(A.get_session(ids[0])), "outside changes never reach memory")

# a failed write leaves memory equal to disk
session_store._write_json = lambda path, value: (_ for _ in ()).throw(OSError("disk full"))
try:
    A.patch_session(ids[0], A.SessionPatchRequest(chat_html="lost"))
    check(False, "the failed write raised")
except OSError:
    pass
session_store._write_json = real_write
mem = canon(everything())
restart()
check(mem == canon(everything()) and "lost" not in mem, "memory matches disk after a failed write")

# ---- damaged content files ----
target = d / "sessions" / f"chat_{ids[3]}.json"
target.write_text('{"messages": [', encoding="utf-8")
(d / "sessions" / f"chat_{ids[0]}.json").unlink()
restart()
got = {s["id"]: s for s in everything()["sessions"]}
check(set(got) == set(ids), "a damaged or missing file never drops the session")
aside = list((d / "sessions").glob(f"chat_{ids[3]}.json.damaged_*"))
check(len(aside) == 1 and aside[0].read_text(encoding="utf-8") == '{"messages": [', "damaged file kept aside")
check(not A._is_empty_session(got[ids[3]]), "a damaged session is never treated as empty")
A.patch_session(ids[3], A.SessionPatchRequest(title="Damaged one"))
A.activate_session(ids[3])
check(aside[0].exists(), "good copy not overwritten")

# damaged index
(d / "sessions" / "index.json").write_text("nonsense", encoding="utf-8")
restart()
check(set(A.known_session_ids()[0]) == set(ids), "damaged index falls back to the previous one")

# ---- restore_general_feedback / brand new dict ----
d = use("newdict")
a, b = A._new_session("A"), A._new_session("B")
with A._lock:
    A._save_unlocked({"version": 1, "active_id": a["id"], "sessions": [a, b]})
a["title"] = "changed after saving"
restart()
check([s["title"] for s in everything()["sessions"]] == ["A", "B"] and A.known_session_ids()[1] == a["id"], "a brand new dict is saved as given")
check(A.restore_general_feedback()["restored"] == 0, "feedback restore runs")

# ---- New twice, duplicate, clear, delete ----
d = use("menu")


async def menu() -> None:
    first = await A.create_session(A.SessionCreateRequest())
    A.patch_session(first["active_id"], A.SessionPatchRequest(messages=[{"role": "user", "text": "x"}]))
    one = await A.create_session(A.SessionCreateRequest())
    two = await A.create_session(A.SessionCreateRequest())
    check(two["reused"] and two["active_id"] == one["active_id"], "New twice reuses the empty session")
    check(len(A.known_session_ids()[0]) == 2, "two sessions")
    dup = A.duplicate_session(first["active_id"])["session"]["id"]
    A.clear_session_chat(dup)
    check(A.get_session(dup)["session"]["messages"] == [], "clear chat")
    named = await A.autoname_session(dup, A.SessionAutonameRequest(prompt="a quiet harbour at dawn"))
    check(named["ok"] and named["title"], "autoname")
    reply = await A.delete_session(dup)
    check(reply["ok"] and dup not in A.known_session_ids()[0], "delete")
    check(not (d / "sessions" / f"chat_{dup}.json").exists(), "deleted session's file removed")


async def no_ai(prompt: str) -> str:
    return ""


A._ai_title = no_ai
asyncio.run(menu())
kept = canon(everything())
restart()
check(canon(everything()) == kept, "menu results survive a restart")

# ---- threads saving and reading ----
d = use("threads")
base = sample(8)
legacy(d, base, base[0]["id"])
everything()
errors: list = []


def work(i: int) -> None:
    sid = base[i]["id"]
    try:
        for n in range(15):
            A.patch_session(sid, A.SessionPatchRequest(chat_html=f"<p>{i}-{n}</p>"))
            A.activate_session(sid)
            A.list_sessions()
            A.get_session(base[(i + 1) % 8]["id"])
            A.known_session_ids()
    except Exception as exc:
        errors.append(repr(exc))


workers = [threading.Thread(target=work, args=(i,)) for i in range(8)]
for w in workers:
    w.start()
for w in workers:
    w.join(60)
check(not errors, f"parallel saving and reading: {errors[:2]}")
restart()
check([s["chat_html"] for s in everything()["sessions"]] == [f"<p>{i}-14</p>" for i in range(8)], "every thread's last save is on disk")

shutil.rmtree(BASE, ignore_errors=True)
print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

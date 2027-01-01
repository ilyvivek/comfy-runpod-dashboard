"""Offline: the three-dots session menu on the server (pin, archive, new like, duplicate, clear chat).

Temp data folder, no network, no pod, never touches dist/.
Run: venv/Scripts/python.exe scripts/test/offline_session_menu.py
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

TMP = Path(tempfile.mkdtemp(prefix="crd_menu_"))
from backend import data_paths                                   # noqa: E402
data_paths.data_dir = lambda: TMP                                # before anything reads a data file

from fastapi import FastAPI                                      # noqa: E402
from fastapi.testclient import TestClient                        # noqa: E402
from backend import sessions_api                                 # noqa: E402

assert sessions_api.data_file(sessions_api.SESSIONS_FILE).parent == TMP, "not the temp data folder"

FAILS: list[str] = []
CHECKS = 0


def check(ok: bool, what: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(what)
        print("FAIL:", what)


app = FastAPI()
app.include_router(sessions_api.router)
api = TestClient(app)


def stored(sid: str) -> dict:
    sessions_api._store = None          # read back from disk
    with sessions_api._lock:
        return next(s for s in sessions_api._load_unlocked()["sessions"] if s["id"] == sid)


def write(*sessions: dict, active: str = "") -> None:
    shutil.rmtree(TMP / "sessions", ignore_errors=True)
    sessions_api._store = None
    (TMP / sessions_api.SESSIONS_FILE).write_text(
        json.dumps({"version": 1, "active_id": active, "sessions": list(sessions)}), encoding="utf-8")


def snap() -> dict:
    return {p.name: p.read_bytes() for p in (TMP / "sessions").iterdir()}


def every_public(sid: str) -> list[dict]:
    listed = api.get("/api/sessions").json()
    return [next(s for s in listed["sessions"] if s["id"] == sid),
            next(s for g in listed["groups"] for s in g["sessions"] if s["id"] == sid),
            api.get(f"/api/sessions/{sid}").json()["session"],
            api.post(f"/api/sessions/{sid}/activate").json()["session"],
            api.patch(f"/api/sessions/{sid}", json={"named_by_ai": False}).json()["session"]]


# ---- an old saved session without the new fields ----
old = {"id": "ses_old", "title": "Old one", "created_at": 1000.0, "updated_at": 1000.0}
write(old, active="ses_old")
api.get("/api/sessions")
first = api.get("/api/sessions/ses_old").json()["session"]
check(first["pinned"] is False and first["archived"] is False, "old session reads pinned/archived false")
r = api.post("/api/sessions/ses_old/duplicate")
check(r.status_code == 200 and r.json()["session"]["title"] == "Old one (copy)", "old session can be duplicated")
r = api.post("/api/sessions/ses_old/clear-chat")
check(r.status_code == 200 and r.json()["session"]["messages_count"] == 0, "old session can be cleared")

# ---- pinned / archived ----
s = sessions_api._new_session("New session")
s.update(created_at=2000.0, updated_at=2000.0)
sid = s["id"]
write(s, active=sid)
for body, want in (({"pinned": True}, (True, False)), ({"archived": True}, (False, True)),
                   ({"pinned": True}, (True, False)), ({"pinned": False}, (False, False)),
                   ({"archived": True}, (False, True))):
    got = api.patch(f"/api/sessions/{sid}", json=body).json()["session"]
    check((got["pinned"], got["archived"]) == want, f"PATCH {body} gives pinned/archived {want}")
    check(got["updated_at"] == 2000.0, f"PATCH {body} keeps updated_at")
    check(all((p["pinned"], p["archived"]) == want for p in every_public(sid)[:4]), f"{body} shows in every reply")
    check(got["empty"] is not (want[0] or want[1]), f"empty flag after {body}")
write(dict(stored(sid), updated_at=2000.0, archived=False, pinned=False), active=sid)
got = api.post(f"/api/sessions/{sid}/save", json={"title": "Renamed", "named_by_ai": True, "pinned": True}).json()["session"]
check(got["updated_at"] == 2000.0 and got["title"] == "Renamed" and got["pinned"], "title + flags by /save keep updated_at")
got = api.patch(f"/api/sessions/{sid}", json={"pinned": False, "cost_usd": 1.0}).json()["session"]
check(got["updated_at"] > 2000.0, "a PATCH with anything else bumps updated_at")
labels = [g["label"] for g in api.get("/api/sessions").json()["groups"]]
check("Pinned" not in labels and "Archived" not in labels, "groups stay by date")

# ---- pinned / archived are never reused by New; like ----
for flag in ("pinned", "archived"):
    keep = sessions_api._new_session("New session")
    keep[flag] = True
    write(keep, active=keep["id"])
    made = api.post("/api/sessions", json={}).json()
    check(made["reused"] is False and made["session"]["id"] != keep["id"], f"{flag} session is not reused")
    check("chat_meta" not in made["session"], "no chat_meta in the reply without like")

src = sessions_api._new_session("Source")
src["chat_meta"] = {"ai_config_id": "cfg1", "conversation_id": "conv", "cost_total": 2}
write(src, active=src["id"])
made = api.post("/api/sessions", json={"like": src["id"]}).json()
check(made["reused"] is False and made["session"]["chat_meta"] == {"ai_config_id": "cfg1"}, "like gives only the AI setup")
check(stored(made["session"]["id"])["chat_meta"] == {"ai_config_id": "cfg1"}, "like is saved")
again = api.post("/api/sessions", json={"like": src["id"]}).json()
check(again["reused"] is True and again["session"]["chat_meta"] == {"ai_config_id": "cfg1"}, "reused reply has chat_meta too")
plain = api.post("/api/sessions", json={"like": made["session"]["id"]}).json()   # like = the spare being reused
check(plain["reused"] is True and plain["session"]["chat_meta"] == {"ai_config_id": "cfg1"}, "like the reused spare itself")
before = snap()
r = api.post("/api/sessions", json={"like": "ses_nope"})
check(r.status_code == 404 and snap() == before, "unknown like = 404, nothing created")

# ---- duplicate ----
picture = TMP / "a.png"
picture.write_bytes(b"x")
full = sessions_api._new_session("Beach")
full.update(created_at=3000.0, updated_at=3000.0, pinned=True, cost_usd=4.2, named_by_ai=True,
            messages=[{"role": "user", "text": "hi"}], messages_count=1,
            history=[{"role": "user", "content": "hi"}], transcript=["hi"],
            chat_html='<div class="action-card" data-approval-id="ap1" data-ses="ses_x" data-run-id="r1">hi</div>',
            inline_images=[{"name": "a.png", "url": "/a.png"}], outputs_deleted=["gone.png"],
            experiment_state={"ratings": {"a": 8}, "general_sent": {"r1": [{"text": "t", "ts": 1}]}},
            chat_meta={"ai_config_id": "cfg1", "conversation_id": "conv", "tokens_total": 5, "cost_total": 2},
            outputs=[{"k": "job:1", "status": "done", "name": "a.png", "run_id": "r1", "pod_k": "pod:1"},
                     {"k": "job:2", "status": "failed", "run_id": "r1", "pod_k": "pod:1"},
                     {"k": "job:3", "status": "open", "run_id": "r2", "pod_k": "pod:1"},
                     {"k": "pod:1", "kind": "pod", "open": True, "pod_id": "abc"}])
write(full, active=full["id"])
original = stored(full["id"])
r = api.post(f"/api/sessions/{full['id']}/duplicate")
body = r.json()
dup = stored(body["session"]["id"])
check(r.status_code == 200 and body["ok"] and dup["id"] != full["id"], "duplicate gives a new session")
check(stored(full["id"]) == original, "the original is untouched")
check(api.get("/api/sessions").json()["active_id"] == full["id"], "duplicate does not activate")
check(dup["created_at"] > 3000.0 and dup["updated_at"] == dup["created_at"], "dates are now")
check(dup["title"] == "Beach (copy)" and not dup["pinned"] and not dup["archived"] and dup["cost_usd"] == 0, "title, flags, cost")
for field in ("messages", "messages_count", "history", "transcript", "inline_images", "outputs_deleted", "experiment_state"):
    check(dup[field] == original[field], f"{field} copied")
check([o["k"] for o in dup["outputs"]] == ["job:1", "job:2"], "only finished records, no pod card")
check(not any("pod_k" in o or "pod_id" in o for o in dup["outputs"]), "no pod ids")
check(dup["chat_meta"] == {"ai_config_id": "cfg1", "tokens_total": 5}, "no conversation id or chat cost")
check(dup["chat_html"] == '<div class="action-card" data-run-id="r1">hi</div>', "no approval id in the chat")
check(body["session"]["owned_keys"] == ["job:1", "job:2"] and picture.read_bytes() == b"x", "pictures listed, file kept")
second = api.post(f"/api/sessions/{full['id']}/duplicate").json()["session"]
third = api.post(f"/api/sessions/{dup['id']}/duplicate").json()["session"]
check((second["title"], third["title"]) == ("Beach (copy 2)", "Beach (copy 3)"), "copy numbers, never (copy) (copy)")
api.patch(f"/api/sessions/{full['id']}", json={"title": "x" * 120})
long1 = api.post(f"/api/sessions/{full['id']}/duplicate").json()["session"]["title"]
long2 = api.post(f"/api/sessions/{full['id']}/duplicate").json()["session"]["title"]
check(len(long1) == 120 and long1.endswith(" (copy)") and len(long2) == 120 and long2.endswith(" (copy 2)"), "titles stay within 120")
check(api.post("/api/sessions/ses_nope/duplicate").status_code == 404, "duplicate unknown = 404")

# ---- clear chat ----
write(full, active=full["id"])
r = api.post(f"/api/sessions/{full['id']}/clear-chat")
cleared = stored(full["id"])
check(r.status_code == 200 and r.json()["ok"], "clear-chat ok")
check(all(not cleared[f] for f in ("messages", "messages_count", "history", "transcript", "chat_html")), "chat emptied")
check(cleared["chat_meta"] == {"ai_config_id": "cfg1", "tokens_total": 5, "cost_total": 2}, "conversation id gone, cost and AI setup kept")
for field in ("title", "outputs", "inline_images", "experiment_state", "cost_usd", "pinned"):
    check(cleared[field] == full[field], f"{field} kept")
check(api.post("/api/sessions/ses_nope/clear-chat").status_code == 404, "clear-chat unknown = 404")

# ---- deleting the open session never opens an archived one ----
write(full, active=full["id"])
other = api.post("/api/sessions", json={"title": "Filed"}).json()["session"]["id"]
api.patch(f"/api/sessions/{other}", json={"archived": True})
last = api.post("/api/sessions", json={"title": "Open one"}).json()["session"]["id"]
check(api.delete(f"/api/sessions/{last}").json()["active_id"] == full["id"], "the newest visible session opens, not the archived one")
only = api.delete(f"/api/sessions/{full['id']}").json()["active_id"]
check(only not in (other, full["id"]) and stored(other)["archived"], "only archived ones left = a fresh session opens, the archived one stays")
write(full, active=full["id"])

# ---- two sessions sharing general comments ----
done = sessions_api.restore_general_feedback()
check(done["restored"] == 0, "restore_general_feedback has nothing to add for these")

print(f"{CHECKS - len(FAILS)}/{CHECKS} checks passed")
sys.exit(1 if FAILS else 0)

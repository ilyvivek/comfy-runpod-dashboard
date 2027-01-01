"""CASES: batch1218_a_create_offline

OFFLINE (real backend modules, a temp folder, no app, no AI call, no money).
Tests the 2026-12-18 Create-page backend work:
  1 sessions round trip: history, transcript, rendered chat, outputs and chat meta are stored per session and read back
  2 outputs and AI memory belong to ONE session (a second session stays empty)
  3 the caps (messages 400, history 240, outputs 400) and the atomic save (no half-written file, no leftover .tmp)
  4 AI naming: a good reply becomes the title; any error falls back to the heuristic title; messy replies are cleaned
  5 the gpu.log parser reads real-format lines (newest valid line wins; junk lines are skipped)

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_a_create_offline
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_ROOT))

name = "batch1218_a_create_offline"
needs_app = False


async def setup(harness: dict) -> None:
    from backend import sessions_api as sa

    tmp = Path(tempfile.mkdtemp(prefix="crd_sessions_"))
    harness["b1218a"] = {"tmp": tmp, "orig": sa.data_file}
    sa.data_file = lambda filename: tmp / filename  # type: ignore[assignment]


async def teardown(harness: dict) -> None:
    from backend import sessions_api as sa

    st = harness.get("b1218a") or {}
    if st.get("orig"):
        sa.data_file = st["orig"]  # type: ignore[assignment]


def _req(sa, **kw):
    return sa.SessionPatchRequest(**kw)


async def _check_round_trip(harness: dict) -> dict:
    from backend import sessions_api as sa

    created = await sa.create_session(sa.SessionCreateRequest(title="New session"))
    sid = created["session"]["id"]
    hist = [{"role": "user", "content": "Create image"}, {"role": "assistant", "content": "Here is a plan ```app-plan```"}]
    sa.patch_session(sid, _req(
        sa, history=hist, transcript=["User: Create image", "Assistant: Here is a plan"],
        chat_html='<div class="msg msg-user">Create image</div><div class="action-card">plan</div>',
        inline_images=[{"name": "a.png", "url": "/outputs/2026-12-18/a.png"}],
        outputs=[{"k": "job:j1", "job_id": "j1", "name": "a.png", "date": "2026-12-18", "status": "done"}],
        chat_meta={"conversation_id": "conv-1", "tokens_total": 1234},
        messages=[{"role": "user", "text": "Create image"}],
    ))
    harness["b1218a"]["sid"] = sid
    got = sa.get_session(sid)["session"]
    problems = []
    if got["history"] != hist:
        problems.append(f"history differs: {got['history']}")
    if len(got["transcript"]) != 2:
        problems.append(f"transcript {got['transcript']}")
    if "action-card" not in got["chat_html"]:
        problems.append("chat_html lost the plan card")
    if got["inline_images"] and got["inline_images"][0].get("name") != "a.png":
        problems.append("inline_images wrong")
    if got["outputs"][0].get("name") != "a.png":
        problems.append("outputs wrong")
    if got["chat_meta"].get("conversation_id") != "conv-1":
        problems.append("chat_meta wrong")
    listed = sa.list_sessions()["sessions"][0]
    if "job:j1" not in (listed.get("owned_keys") or []):
        problems.append(f"owned_keys missing job:j1: {listed.get('owned_keys')}")
    # reread from DISK as a fresh process would
    raw = json.loads((harness["b1218a"]["tmp"] / "sessions.json").read_text(encoding="utf-8"))
    on_disk = next(s for s in raw["sessions"] if s["id"] == sid)
    if len(on_disk.get("history") or []) != 2:
        problems.append("history not on disk")
    return {"ok": not problems, "evidence": "; ".join(problems) or f"session {sid}: history 2, transcript 2, html {len(got['chat_html'])} chars, outputs 1, owned_keys {listed['owned_keys']}"}


async def _check_per_session(harness: dict) -> dict:
    from backend import sessions_api as sa

    first = harness["b1218a"]["sid"]
    second = (await sa.create_session(sa.SessionCreateRequest(title="Second")))["session"]["id"]
    b = sa.get_session(second)["session"]
    a = sa.activate_session(first)["session"]
    ok = (not b["history"] and not b["outputs"] and not b["chat_html"] and len(a["history"]) == 2 and len(a["outputs"]) == 1)
    return {"ok": ok, "evidence": f"new session: history {len(b['history'])}, outputs {len(b['outputs'])}, html {len(b['chat_html'])}; first session after activate: history {len(a['history'])}, outputs {len(a['outputs'])}"}


async def _check_caps_and_atomic(harness: dict) -> dict:
    from backend import sessions_api as sa

    sid = harness["b1218a"]["sid"]
    sa.patch_session(sid, _req(
        sa,
        messages=[{"role": "user", "text": f"m{i}"} for i in range(500)],
        history=[{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 10} for i in range(300)],
        outputs=[{"k": f"img:{i}.png", "name": f"{i}.png"} for i in range(500)],
    ))
    got = sa.get_session(sid)["session"]
    tmp = harness["b1218a"]["tmp"]
    leftovers = [p.name for p in tmp.iterdir() if p.suffix == ".tmp" or p.name.endswith(".json.tmp")]
    json.loads((tmp / "sessions.json").read_text(encoding="utf-8"))
    ok = len(got["messages"]) == sa.MAX_MESSAGES == 400 and len(got["history"]) == sa.MAX_HISTORY == 240 and len(got["outputs"]) == sa.MAX_OUTPUTS == 400 and not leftovers
    last = got["messages"][-1]["text"]
    return {"ok": ok and last == "m499", "evidence": f"messages {len(got['messages'])} (cap 400, newest kept: {last}), history {len(got['history'])} (cap 240), outputs {len(got['outputs'])} (cap 400), leftover temp files: {leftovers}, file parses"}


async def _check_ai_naming(harness: dict) -> dict:
    from backend import sessions_api as sa

    sid = (await sa.create_session(sa.SessionCreateRequest(title="New session")))["session"]["id"]
    orig = sa._ai_title
    notes = []
    try:
        async def good(prompt):
            return "Velvet Hour"
        sa._ai_title = good  # type: ignore[assignment]
        r1 = await sa.autoname_session(sid, sa.SessionAutonameRequest(prompt="a woman in a neon-lit alley"))
        notes.append(f"AI path -> {r1['title']!r} ({r1['source']})")
        ok1 = r1["title"] == "Velvet Hour" and r1["source"] == "ai"

        sid2 = (await sa.create_session(sa.SessionCreateRequest(title="New session")))["session"]["id"]

        async def bad(prompt):
            return ""  # what _ai_title returns on ANY error
        sa._ai_title = bad  # type: ignore[assignment]
        r2 = await sa.autoname_session(sid2, sa.SessionAutonameRequest(prompt="Create an image of a red car at sunset"))
        notes.append(f"fallback -> {r2['title']!r} ({r2['source']})")
        ok2 = r2["source"] == "heuristic" and "Red Car" in r2["title"]
    finally:
        sa._ai_title = orig  # type: ignore[assignment]

    cleaned = [sa._clean_ai_title(x) for x in ['"Golden Hour Glow."', "Title: Midnight Rain\nbecause...", "", "word " * 12]]
    ok3 = cleaned == ["Golden Hour Glow", "Midnight Rain", "", ""]
    notes.append(f"cleaning -> {cleaned}")

    # the real _ai_title must swallow errors (no key / no network) and return '' instead of raising
    try:
        # no network and no subscription call in a free test: make the AI client fail like an outage would
        from backend import assistant as _as
        from backend.ai_engines import router as _rt

        _as._openrouter_api_key = lambda: "test-key"  # type: ignore[assignment]
        _rt.needs_openrouter_key = lambda: True  # type: ignore[assignment]

        def _boom(timeout):
            raise RuntimeError("simulated outage")
        _rt.make_client = _boom  # type: ignore[assignment]
        v = await asyncio.wait_for(sa._ai_title("x"), 40)
        notes.append(f"real _ai_title without a working AI returned {v!r} (no exception)")
        ok4 = isinstance(v, str)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"real _ai_title raised {exc!r}")
        ok4 = False
    return {"ok": ok1 and ok2 and ok3 and ok4, "evidence": " | ".join(notes)}


async def _check_gpu_parser(harness: dict) -> dict:
    from backend.gpu_live_api import parse_gpu_log

    log = (
        "[gpu] 12:00:00 3, 41, 520, 24564\n"
        "[gpu] 12:00:05 97, 66, 18234, 24564\n"
        "[gpu] 12:00:10 [N/A], [N/A], [N/A], [N/A]\n"
        "[gpu] 12:00:15 88, 71, 19001, 24564\n"
        "[gpu] 12:00:20 9"  # half-written last line
    )
    s = parse_gpu_log(log)
    ok1 = bool(s) and s["util_pct"] == 88 and s["temp_c"] == 71 and s["vram_used_mb"] == 19001 and s["vram_total_mb"] == 24564 and s["sample_clock_utc"] == "12:00:15"
    none1 = parse_gpu_log("(no gpu.log yet - nvidia-smi may not be available)")
    none2 = parse_gpu_log("[gpu] nvidia-smi not found - GPU logging disabled")
    ok2 = none1 is None and none2 is None
    return {"ok": ok1 and ok2, "evidence": f"newest valid line -> {s}; placeholders -> {none1}, {none2}"}


checks = [
    {"name": "session stores history, transcript, chat, outputs, meta and reads them back", "fn": _check_round_trip},
    {"name": "a new session is empty; outputs and AI memory belong to one session", "fn": _check_per_session},
    {"name": "caps hold and the save is atomic", "fn": _check_caps_and_atomic},
    {"name": "AI naming with fallback and cleaning", "fn": _check_ai_naming},
    {"name": "gpu.log parser reads real-format lines", "fn": _check_gpu_parser},
]

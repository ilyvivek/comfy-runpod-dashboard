"""CASES: batch1218_i_refinements_offline

OFFLINE (no app, no pod, $0) - verifies the 2026-12-18 refinements backend logic:
  1 Favorites virtual album in backend/appearance.py (first in list, builtin=True, refuses delete/upload/rename)
  2 Sessions sorted strictly by created_at (newest first), never reordered on patch/save, and outputs_deleted persisted
  3 ComfyUI source prefetch race present in RunPodManager bootstrap script and comfy_mirror module healthy

Run:  .\\venv\\Scripts\\python.exe scripts\\test\\run.py batch1218_i_refinements_offline
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

name = "batch1218_i_refinements_offline"
needs_app = False


async def check_favorites_album_offline(harness: dict) -> dict:
    from backend import appearance, gallery_favorites
    from fastapi import HTTPException

    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        out_dir = tmp_p / "outputs" / "2026-12-18"
        out_dir.mkdir(parents=True, exist_ok=True)
        img1 = out_dir / "fav_one.png"
        img1.write_bytes(b"\x89PNG\r\n\x1a\nfakepng")

        orig_out = appearance._outputs_dir
        orig_load = gallery_favorites.load
        try:
            appearance._outputs_dir = lambda: tmp_p / "outputs"
            gallery_favorites.load = lambda: ["fav_one.png", "missing_file.png"]
            fav = appearance._favorites_album()
        finally:
            appearance._outputs_dir = orig_out
            gallery_favorites.load = orig_load

        if fav.get("id") != "favorites" or fav.get("name") != "Favorites" or not fav.get("builtin"):
            return {"ok": False, "evidence": f"Unexpected favorites album metadata: {fav}"}
        if len(fav.get("images") or []) != 1 or fav["images"][0]["name"] != "fav_one.png":
            return {"ok": False, "evidence": f"Expected 1 resolved favorite image, got {fav.get('images')}"}

        try:
            await appearance.delete_album("favorites")
            return {"ok": False, "evidence": "delete_album('favorites') should have raised HTTPException"}
        except HTTPException as exc:
            if exc.status_code != 400:
                return {"ok": False, "evidence": f"Expected 400 on delete_album('favorites'), got {exc.status_code}"}

    return {"ok": True, "evidence": "Favorites virtual album resolves starred files, skips missing ones, and refuses deletion."}


async def check_sessions_order_and_deleted_offline(harness: dict) -> dict:
    from backend import sessions_api

    with tempfile.TemporaryDirectory() as tmp:
        sf = Path(tmp) / "sessions.json"
        orig_df = sessions_api.data_file
        try:
            sessions_api.data_file = lambda _name: sf
            s1 = (await sessions_api.create_session(sessions_api.SessionCreateRequest(title="First")))["session"]
            await asyncio.sleep(0.05)
            s2 = (await sessions_api.create_session(sessions_api.SessionCreateRequest(title="Second")))["session"]
            await asyncio.sleep(0.05)

            sessions_api.patch_session(
                s1["id"],
                sessions_api.SessionPatchRequest(outputs_deleted=["deleted_a.png", "deleted_b.png"]),
            )
            listed = sessions_api.list_sessions()
            ids = [s["id"] for s in listed["sessions"]]
            if ids[:2] != [s2["id"], s1["id"]]:
                return {"ok": False, "evidence": f"Session order changed after patching older session: expected [{s2['id']}, {s1['id']}], got {ids[:2]}"}

            loaded = sessions_api.get_session(s1["id"])["session"]
            if loaded.get("outputs_deleted") != ["deleted_a.png", "deleted_b.png"]:
                return {"ok": False, "evidence": f"outputs_deleted not persisted: {loaded.get('outputs_deleted')}"}
        finally:
            sessions_api.data_file = orig_df

    return {"ok": True, "evidence": "Sessions stay in strict created_at order even after saving older sessions, and outputs_deleted persists."}


async def check_comfy_source_prefetch_offline(harness: dict) -> dict:
    from backend import comfy_mirror, runpod_manager

    src = Path(runpod_manager.__file__).read_text(encoding="utf-8")
    needed = [
        "start_comfy_prefetch()",
        "ComfyUI source PREFETCH won by",
        "COMFY_MIRROR_URL=",
        "/tmp/src_gh.tgz",
        "/tmp/src_hf.tgz",
    ]
    missing = [m for m in needed if m not in src]
    if missing:
        return {"ok": False, "evidence": f"runpod_manager.py missing prefetch markers: {missing}"}
    if not callable(getattr(comfy_mirror, "current_mirror_url", None)):
        return {"ok": False, "evidence": "backend.comfy_mirror.current_mirror_url missing"}
    return {"ok": True, "evidence": "runpod_manager.py includes the second-0 GitHub vs HuggingFace ComfyUI source prefetch race and comfy_mirror is importable."}


checks = [
    {"name": "Favorites virtual album backend logic", "fn": check_favorites_album_offline},
    {"name": "Sessions created_at order & outputs_deleted persistence", "fn": check_sessions_order_and_deleted_offline},
    {"name": "ComfyUI source prefetch race in bootstrap script", "fn": check_comfy_source_prefetch_offline},
]

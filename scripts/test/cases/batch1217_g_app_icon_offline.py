"""CASES: batch1217_g_app_icon_offline

OFFLINE (no app, no pod, no network, free). Tests the app-icon picker backend and helpers:
icons.json vs files, appearance.json read-modify-write, the build-time icon choice,
shortcut-target matching and the tray tooltip text. All writes go to temp folders.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from helpers.b1213 import ROOT, blog  # noqa: E402

name = "batch1217_g_app_icon_offline"
needs_app = False


async def setup(harness: dict) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))


async def teardown(harness: dict) -> None:
    pass


async def _check_icons_files(harness: dict) -> dict:
    from backend.app_icon import load_icons, icons_dir
    icons = load_icons()
    missing = [f"{i['id']}.{e}" for i in icons for e in ("svg", "png", "ico") if not (icons_dir() / f"{i['id']}.{e}").is_file()]
    ids = [i["id"] for i in icons]
    if len(icons) != 15 or "silk" not in ids or missing:
        return {"ok": False, "evidence": f"{len(icons)} icons, silk present={'silk' in ids}, missing files={missing}"}
    return {"ok": True, "evidence": f"15 icons in icons.json, all svg/png/ico files present: {ids}"}


async def _check_appearance_rmw(harness: dict) -> dict:
    from backend.app_icon import update_appearance_key, read_appearance, current_icon_id, tray_mode_enabled
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "appearance.json"
        if read_appearance(p) != {} or current_icon_id(p) != "silk":
            return {"ok": False, "evidence": "missing file should read as {} and default to silk"}
        p.write_text(json.dumps({"theme": "dusk", "other": [1, 2]}), encoding="utf-8")
        update_appearance_key("app_icon", "bow", p)
        update_appearance_key("tray_mode", True, p)
        d = json.loads(p.read_text(encoding="utf-8"))
        leftovers = [f.name for f in Path(td).iterdir() if f.name != "appearance.json"]
        ok = d == {"theme": "dusk", "other": [1, 2], "app_icon": "bow", "tray_mode": True} and not leftovers \
            and current_icon_id(p) == "bow" and tray_mode_enabled(p)
        return {"ok": ok, "evidence": f"file now {d}, leftover temp files {leftovers}"}


async def _check_generate_icon(harness: dict) -> dict:
    import generate_icon as g
    with tempfile.TemporaryDirectory() as td:
        ap = Path(td) / "appearance.json"
        if g.chosen_icon_id(ap) != "silk":
            return {"ok": False, "evidence": "absent file should give silk"}
        ap.write_text(json.dumps({"app_icon": "candle", "x": 1}), encoding="utf-8")
        f = g.chosen_icon_file(ap)
        if not f or f.name != "candle.ico":
            return {"ok": False, "evidence": f"picked {f}"}
        ap.write_text(json.dumps({"app_icon": "nonexistent"}), encoding="utf-8")
        f2 = g.chosen_icon_file(ap)
        return {"ok": bool(f2) and f2.name == "silk.ico", "evidence": f"candle chosen -> {f.name}; unknown id falls back to {f2.name if f2 else None}"}


async def _check_shortcut_matching(harness: dict) -> dict:
    from backend.app_icon import shortcut_targets_exe, shortcut_needs_icon_update
    exe = r"F:\Stash\comfy-runpod-dashboard\dist\ComfyRunPodDashboard.exe"
    cases = [
        (shortcut_targets_exe(exe.lower(), exe), True),
        (shortcut_targets_exe('"' + exe + '"', exe), True),
        (shortcut_targets_exe(r"C:\Windows\notepad.exe", exe), False),
        (shortcut_targets_exe("", exe), False),
        (shortcut_targets_exe(exe, ""), False),
        (shortcut_needs_icon_update("", r"C:\a\app_icon.ico"), True),
        (shortcut_needs_icon_update(r"C:\a\app_icon.ico,0", r"c:\A\app_icon.ico"), False),
        (shortcut_needs_icon_update(r"C:\other.ico,0", r"C:\a\app_icon.ico"), True),
    ]
    bad = [i for i, (got, want) in enumerate(cases) if got != want]
    return {"ok": not bad, "evidence": f"{len(cases)} matching cases, wrong ones at index {bad}"}


async def _check_tray_text(harness: dict) -> dict:
    from backend.app_icon import tray_status_text
    got = [
        tray_status_text({"status": "offline"}),
        tray_status_text({"status": "running", "estimated_cost": 0.4213}),
        tray_status_text({"status": "starting", "estimated_cost": 0}),
        tray_status_text(None),
    ]
    want = [("No pod \u00b7 nothing billing", False), ("Pod running \u00b7 $0.42 so far", True),
            ("Pod starting \u00b7 $0.00 so far", True), ("Comfy not reachable", False)]
    return {"ok": got == want, "evidence": f"got {got}"}


checks = [
    {"name": "icons.json matches the files on disk", "fn": _check_icons_files},
    {"name": "appearance.json read-modify-write keeps other keys", "fn": _check_appearance_rmw},
    {"name": "build picks the chosen .ico (silk default)", "fn": _check_generate_icon},
    {"name": "shortcut target / icon matching", "fn": _check_shortcut_matching},
    {"name": "tray tooltip text", "fn": _check_tray_text},
]

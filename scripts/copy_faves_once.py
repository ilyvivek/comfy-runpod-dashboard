"""ONE-TIME: copy every CURRENT favorite into the faves folder.

App-independent (user request 2026-11-28): a standalone script that reads the
favorites list the app saved and copies each favorited image into
C:\\Users\\Public\\Downloads\\ComfyUI Faves. It does NOT import the app, does NOT
need the app running, and does NOT change the favorites list. It uses only the
Python standard library, so any Python 3 works.

Run it once (either line):

    .\\venv\\Scripts\\python.exe scripts\\copy_faves_once.py
    python scripts\\copy_faves_once.py

Re-running is safe (it just re-copies). Images it cannot find are reported.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

FAVES_DIR = Path(r"C:\Users\Public\Downloads\ComfyUI Faves")


def _find_data_dir() -> Path:
    """The ONE data store: the `dist/` folder (the exe's home)."""
    repo = Path(__file__).resolve().parent.parent  # scripts/ -> project root
    dist = repo / "dist"
    return dist if dist.exists() else repo


def _find_outputs(data_dir: Path) -> Path:
    """The outputs folder the app writes to (dist/outputs)."""
    for candidate in (data_dir / "outputs", data_dir.parent / "outputs"):
        if candidate.exists():
            return candidate
    return data_dir / "outputs"


def main() -> int:
    data_dir = _find_data_dir()
    fav_file = data_dir / "gallery_favorites.json"
    outputs = _find_outputs(data_dir)

    print("=== Copy favorites into the faves folder (one-time) ===")
    print(f"Favorites file : {fav_file}")
    print(f"Outputs folder : {outputs}")
    print(f"Faves folder   : {FAVES_DIR}")
    print()

    if not fav_file.exists():
        print("No gallery_favorites.json found — nothing to copy.")
        return 1
    try:
        raw = json.loads(fav_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Could not read the favorites file: {exc}")
        return 1

    names = raw.get("favorites", []) if isinstance(raw, dict) else raw
    names = [str(n).strip() for n in names if str(n).strip()]
    if not names:
        print("The favorites list is empty — nothing to copy.")
        return 0

    FAVES_DIR.mkdir(parents=True, exist_ok=True)

    copied = missing = skipped = 0
    for name in names:
        if "/" in name or "\\" in name or name in (".", ".."):
            print(f"  SKIP (invalid name): {name}")
            skipped += 1
            continue
        matches = [p for p in outputs.rglob(name) if p.is_file()]
        if not matches:
            print(f"  MISSING (not found under outputs): {name}")
            missing += 1
            continue
        src = matches[0]
        try:
            shutil.copy2(src, FAVES_DIR / src.name)
            print(f"  copied {src.name}")
            copied += 1
        except OSError as exc:
            print(f"  FAILED to copy {src.name}: {exc}")
            missing += 1

    print()
    print(f"Done. {copied} copied, {missing} missing/failed, {skipped} skipped (of {len(names)} favorite(s)).")
    print(f"Faves folder: {FAVES_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

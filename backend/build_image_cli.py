"""CLI entry point for building + pushing the tiered GHCR images.

Used by scripts/build_image.bat. Builds every STALE per-family image, or a
single named family when passed as an argument. This is the manual/end-of-session
rebuild path (the app also triggers it in the background via POST /api/image/rebuild).

Run from the project root:
    .\\venv\\Scripts\\python.exe -m backend.build_image_cli [family]
"""
from __future__ import annotations

import sys

from backend.image_builder import (
    build_and_push,
    group_library_by_family,
    load_manifest,
)
from backend.recipe_library import load_library


def main(argv: list[str]) -> int:
    lib = load_library()
    grouped = group_library_by_family(lib)
    manifest = load_manifest()
    families = manifest.get("families", {})

    target = argv[1] if len(argv) > 1 else None
    if target:
        if target not in grouped:
            print(f"[build_image] Family '{target}' not found in the library. Known: {list(grouped)}")
            return 1
        targets = [target]
    else:
        # Build every family that is stale OR not yet built.
        targets = [
            fam for fam in grouped
            if fam not in families or families[fam].get("stale")
        ]
        if not targets:
            print("[build_image] No stale or unbuilt family images to build.")
            return 0

    print(f"[build_image] Building {len(targets)} family image(s): {targets}")
    ok = True
    for fam in targets:
        print(f"[build_image] === Building family '{fam}' ===")
        result = build_and_push(fam, grouped[fam])
        if not result.get("ok"):
            print(f"[build_image] FAILED family '{fam}': {result.get('error')}")
            ok = False
        else:
            print(f"[build_image] OK family '{fam}': {result.get('image')} ({result.get('baked')} baked model(s))")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
"""CLI entry point for building + pushing the tiered GHCR images.

Used by scripts/build_image.bat. Builds the ComfyUI-only BASE image (if
missing/stale) plus every STALE per-family image, or a single named family
when passed as an argument. This is the manual/end-of-session rebuild path
(the app also triggers it in the background via POST /api/image/rebuild).

Run from the project root:
    .\\venv\\Scripts\\python.exe -m backend.build_image_cli [family]
"""
from __future__ import annotations

import sys

from backend.image_builder import (
    BASE_FAMILY,
    build_and_push,
    build_base_image,
    group_library_by_family,
    load_library_for_build,
    load_manifest,
)


def main(argv: list[str]) -> int:
    lib = load_library_for_build()
    grouped = group_library_by_family(lib)
    manifest = load_manifest()
    families = manifest.get("families", {})
    base = manifest.get("base") or {}

    target = argv[1] if len(argv) > 1 else None
    if target:
        if target == BASE_FAMILY:
            targets = [BASE_FAMILY]
        elif target not in grouped:
            print(f"[build_image] Family '{target}' not found in the library. Known: {list(grouped)} + '{BASE_FAMILY}'")
            return 1
        else:
            targets = [target]
    else:
        # Build the base image if it is missing or stale, plus every family
        # that is stale OR not yet built.
        targets = []
        if not base.get("image") or base.get("stale"):
            targets.append(BASE_FAMILY)
        targets += [
            fam for fam in grouped
            if fam not in families or families[fam].get("stale")
        ]
        if not targets:
            print("[build_image] No stale or unbuilt images to build.")
            return 0

    print(f"[build_image] Building {len(targets)} image(s): {targets}")
    ok = True
    for fam in targets:
        if fam == BASE_FAMILY:
            print(f"[build_image] === Building the ComfyUI-only base image ===")
            result = build_base_image()
            if not result.get("ok"):
                print(f"[build_image] FAILED base image: {result.get('error')}")
                ok = False
            else:
                print(f"[build_image] OK base image: {result.get('image')} ({len(result.get('baked') or [])} baked model(s))")
            continue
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
"""CLI entry point for building + pushing the ComfyUI-only BASE image.

Used by scripts/build_image.bat. Builds ONLY the ComfyUI-only base image
(ComfyUI + pip + the baked custom-node packs + pod_status_helper, NO models).
All models download at pod start — nothing is baked into the image.

Run from the project root:
    .\\venv\\Scripts\\python.exe -m backend.build_image_cli
"""
from __future__ import annotations

import sys

from backend.image_builder import build_base_image, load_manifest


def main(argv: list[str]) -> int:
    manifest = load_manifest()
    base = manifest.get("base") or {}

    # Build the base image if it is missing or stale. (It is never "stale" from
    # new models — it has no models — so this is effectively a one-time build.)
    if base.get("image") and not base.get("stale"):
        print(f"[build_image] ComfyUI base image already built: {base.get('image')} — nothing to do.")
        return 0

    print("[build_image] === Building the ComfyUI-only base image (no models) ===")
    result = build_base_image()
    if not result.get("ok"):
        print(f"[build_image] FAILED base image: {result.get('error')}")
        return 1
    size = result.get("size_gb")
    size_txt = f", uncompressed size ~{size:.2f} GB" if size is not None else ""
    print(f"[build_image] OK base image: {result.get('image')} (ComfyUI + {len(result.get('baked') or [])} baked model(s), no models baked{size_txt})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
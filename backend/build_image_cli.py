"""CLI entry point for building + pushing the ComfyUI-only BASE image.

Used by scripts/build_image.bat. Builds ONLY the ComfyUI-only base image
(ComfyUI + pip + the baked custom-node packs + pod_status_helper, NO models).
All models download at pod start — nothing is baked into the image.

Run from the project root:
    .\\venv\\Scripts\\python.exe -m backend.build_image_cli [--force]
    --force  rebuild even if the manifest says it is already built (e.g. after
             a Dockerfile change like the ENTRYPOINT fix).
"""
from __future__ import annotations

import sys

from backend.image_builder import _dockerfile_fp, build_base_image, load_manifest


def main(argv: list[str]) -> int:
    force = "--force" in argv
    manifest = load_manifest()
    base = manifest.get("base") or {}

    # Build the base image if it is missing, stale, or the Dockerfile
    # fingerprint changed (a Dockerfile edit like the ENTRYPOINT [] fix must
    # trigger a rebuild — otherwise a broken image silently keeps being used,
    # seen live 2026-08-28). --force always rebuilds.
    fp_stale = bool(base.get("dockerfile_fp") and base.get("dockerfile_fp") != _dockerfile_fp())
    if not force and base.get("image") and not base.get("stale") and not fp_stale:
        print(f"[build_image] ComfyUI base image already built: {base.get('image')} — nothing to do. (Use --force to rebuild.)")
        return 0
    if fp_stale:
        print(f"[build_image] Base image Dockerfile fingerprint changed ({base.get('dockerfile_fp')} -> {_dockerfile_fp()}) — rebuilding.")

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
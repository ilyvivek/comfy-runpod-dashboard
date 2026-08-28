"""Make the GHCR ComfyUI base image PUBLIC so RunPod can pull it.

RunPod has NO GitHub credentials, so it can only pull PUBLIC images. If the
image is private, pod creation fails with:
    IMAGE_AUTH_ERROR: unauthorized to use image ghcr.io/<user>/comfy-base:latest

This script flips the package visibility to public via the GitHub API. It reads
GHCR_TOKEN from .env (never logs it) and requires a token with "packages: write"
permission on the package.

Usage:
    .\\venv\\Scripts\\python.exe scripts\\make_image_public.py

After running, verify with:
    .\\venv\\Scripts\\python.exe -c "import httpx; print(httpx.get('https://ghcr.io/token?scope=repository:comfyrunpod/comfy-base:pull').status_code)"
    (200 = public, 401 = still private)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import httpx


def _load_env() -> dict[str, str]:
    merged: dict[str, str] = {}
    for path in (Path("dist/.env"), Path(".env")):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip()
            if v and k not in merged:
                merged[k] = v
    return merged


def main() -> int:
    env = _load_env()
    user = env.get("GHCR_USER", "").strip()
    token = env.get("GHCR_TOKEN", "").strip()
    if not user or not token:
        print("[make-public] ERROR: GHCR_USER and GHCR_TOKEN must be set in .env.")
        return 1

    # The package name is the image repo name (without the ghcr.io/<user>/ prefix).
    package = "comfy-base"
    url = f"https://api.github.com/user/packages/container/{package}/visibility"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    print(f"[make-public] Setting GHCR package '{package}' visibility to PUBLIC...")
    r = httpx.patch(url, json={"visibility": "public"}, headers=headers, timeout=30.0)
    if r.status_code in (200, 204):
        print(f"[make-public] OK — package '{package}' is now PUBLIC (HTTP {r.status_code}).")
    else:
        print(f"[make-public] FAILED: HTTP {r.status_code} — {r.text[:400]}")
        print("[make-public] The token needs 'packages: write' permission on this package.")
        print("[make-public] Alternative: set it manually at https://github.com/settings/packages")
        return 1

    # Verify anonymously (200 = public, 401 = still private).
    check = httpx.get(f"https://ghcr.io/token?scope=repository:{user.lower()}/{package}:pull", timeout=30.0)
    if check.status_code == 200:
        print(f"[make-public] VERIFIED: anonymous pull now works (HTTP {check.status_code}) — RunPod can pull it.")
    else:
        print(f"[make-public] WARNING: anonymous pull still returns HTTP {check.status_code} — the image may still be private.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
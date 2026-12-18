"""ComfyUI source mirror on the user's own HuggingFace account.

WHY (user decision 2026-12-18, "cheap GPUs fail to start"): the pod logs showed
that on COMMUNITY-cloud machines the ~12 MiB ComfyUI source tarball from
GitHub's codeload CDN took 100-144 s (pods nl4sgttpuniiaa, z9251y6kbzia73,
93ljfckmsd957w), while the same machines pull 13 GB of models from HuggingFace
in about a minute. Every pod waits on that source before it can install
ComfyUI's packages and start, so these pods crossed the 180 s boot limit.

WHAT: the app keeps an exact copy of GitHub's ComfyUI master tarball in a
PRIVATE HuggingFace repo of the user (`<user>/comfyui-source-mirror`). The pod
bootstrap downloads the source from BOTH places at once and keeps whichever
finishes first (runpod_manager.generate_bootstrap_script). The copy is refreshed
when GitHub's master commit changes (checked at startup and at most every few
hours, in the background — never blocks a launch).

Everything here is best-effort: any failure only means the pod uses GitHub
alone, exactly as before. Log prefix: [ComfyMirror].
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from backend.config import HF_TOKEN
from backend.data_paths import data_file

logger = logging.getLogger("comfy_mirror")

MIRROR_REPO = "comfyui-source-mirror"
MIRROR_FILE = "comfyui-master.tar.gz"
STATE_FILE = "comfy_mirror.json"
GITHUB_COMMIT_API = "https://api.github.com/repos/comfyanonymous/ComfyUI/commits/master"
GITHUB_TARBALL = "https://codeload.github.com/comfyanonymous/ComfyUI/tar.gz/refs/heads/master"
RECHECK_EVERY_S = 4 * 3600

_lock = asyncio.Lock()
_last_check = 0.0


def _load_state() -> dict[str, Any]:
    try:
        return json.loads(data_file(STATE_FILE).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state: dict[str, Any]) -> None:
    path = data_file(STATE_FILE)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(path)


def current_mirror_url() -> str:
    """The HF resolve URL of the mirrored tarball, or "" when no copy exists yet.

    Synchronous and file-only, so the bootstrap builder can call it freely.
    """
    if not HF_TOKEN:
        return ""
    st = _load_state()
    url = str(st.get("url") or "")
    return url if url.startswith("https://huggingface.co/") else ""


async def _hf_username_v2() -> str:
    """HF username for the token. VERIFIED 2026-12-18: the old /api/whoami answers
    HTTP 401 for a valid write token; /api/whoami-v2 answers 200 with "name"."""
    from backend.hf_upload import _hf_headers
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get("https://huggingface.co/api/whoami-v2", headers=_hf_headers())
    if resp.status_code != 200:
        raise RuntimeError(f"HuggingFace whoami-v2 returned HTTP {resp.status_code} (expected 200) — check HF_TOKEN")
    name = str(resp.json().get("name") or "")
    if not name:
        raise RuntimeError("HuggingFace whoami-v2 returned no username")
    return name


async def _ensure_private_repo(client: httpx.AsyncClient, headers: dict[str, str], username: str) -> None:
    resp = await client.get(f"https://huggingface.co/api/models/{username}/{MIRROR_REPO}", headers=headers)
    if resp.status_code == 200:
        return
    create = await client.post(
        "https://huggingface.co/api/repos/create",
        headers=headers,
        json={"type": "model", "name": MIRROR_REPO, "private": True},
    )
    if create.status_code not in (200, 201, 409):
        raise RuntimeError(f"could not create the private repo {username}/{MIRROR_REPO} (HTTP {create.status_code}): {create.text[:200]}")
    logger.info("[ComfyMirror] Created the PRIVATE HuggingFace repo %s/%s for the ComfyUI source copy.", username, MIRROR_REPO)


async def _upload_file(username: str, data: bytes) -> str:
    """Upload one file to the mirror repo with HuggingFace's standard Hub protocol:
    preupload (ask regular vs LFS) -> LFS batch + PUT when LFS -> NDJSON commit.
    Returns the resolve URL."""
    import base64
    import hashlib

    from backend.hf_upload import _hf_headers

    repo_id = f"{username}/{MIRROR_REPO}"
    auth = _hf_headers()
    oid = hashlib.sha256(data).hexdigest()
    async with httpx.AsyncClient(timeout=300.0, follow_redirects=True) as client:
        pre = await client.post(
            f"https://huggingface.co/api/models/{repo_id}/preupload/main",
            headers=auth,
            json={"files": [{"path": MIRROR_FILE, "size": len(data), "sample": base64.b64encode(data[:512]).decode()}]},
        )
        if pre.status_code != 200:
            raise RuntimeError(f"preupload check returned HTTP {pre.status_code}: {pre.text[:200]}")
        mode = ((pre.json().get("files") or [{}])[0]).get("uploadMode") or "lfs"
        logger.info("[ComfyMirror] HuggingFace asked for a '%s' upload of %s (%d bytes).", mode, MIRROR_FILE, len(data))
        if mode == "lfs":
            batch = await client.post(
                f"https://huggingface.co/{repo_id}.git/info/lfs/objects/batch",
                headers=dict(auth, **{"Accept": "application/vnd.git-lfs+json", "Content-Type": "application/vnd.git-lfs+json"}),
                json={"operation": "upload", "transfers": ["basic"], "objects": [{"oid": oid, "size": len(data)}], "hash_algo": "sha256"},
            )
            if batch.status_code != 200:
                raise RuntimeError(f"LFS batch returned HTTP {batch.status_code}: {batch.text[:200]}")
            obj = (batch.json().get("objects") or [{}])[0]
            if obj.get("error"):
                raise RuntimeError(f"LFS batch refused the file: {obj.get('error')}")
            actions = obj.get("actions") or {}
            up = actions.get("upload")
            if up:  # absent when HF already has these exact bytes
                put = await client.put(up["href"], headers=up.get("header") or {}, content=data)
                if put.status_code not in (200, 201):
                    raise RuntimeError(f"LFS upload PUT returned HTTP {put.status_code}: {put.text[:200]}")
                ver = actions.get("verify")
                if ver:
                    vr = await client.post(ver["href"], headers=dict(auth, **(ver.get("header") or {})), json={"oid": oid, "size": len(data)})
                    if vr.status_code not in (200, 201):
                        raise RuntimeError(f"LFS verify returned HTTP {vr.status_code}: {vr.text[:200]}")
            file_line = {"key": "lfsFile", "value": {"path": MIRROR_FILE, "algo": "sha256", "oid": oid, "size": len(data)}}
        else:
            file_line = {"key": "file", "value": {"path": MIRROR_FILE, "encoding": "base64", "content": base64.b64encode(data).decode()}}
        body = "\n".join(json.dumps(x) for x in (
            {"key": "header", "value": {"summary": "Update ComfyUI source copy", "description": "Uploaded by the Comfy RunPod Dashboard"}},
            file_line,
        ))
        commit = await client.post(
            f"https://huggingface.co/api/models/{repo_id}/commit/main",
            headers=dict(auth, **{"Content-Type": "application/x-ndjson"}),
            content=body.encode(),
        )
        if commit.status_code not in (200, 201):
            raise RuntimeError(f"commit returned HTTP {commit.status_code}: {commit.text[:200]}")
    return f"https://huggingface.co/{repo_id}/resolve/main/{MIRROR_FILE}"


async def refresh_mirror(force: bool = False) -> dict[str, Any]:
    """Make sure the HF copy matches GitHub's current ComfyUI master. Never raises."""
    global _last_check
    if not HF_TOKEN:
        logger.info("[ComfyMirror] No HF_TOKEN set — skipping the ComfyUI source copy (pods use GitHub only).")
        return {"ok": False, "error": "no HF_TOKEN"}
    if not force and time.time() - _last_check < RECHECK_EVERY_S:
        return {"ok": True, "skipped": "checked recently"}
    if _lock.locked():
        return {"ok": True, "skipped": "a refresh is already running"}
    async with _lock:
        _last_check = time.time()
        state = _load_state()
        try:
            async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                gh = await client.get(GITHUB_COMMIT_API, headers={"Accept": "application/vnd.github+json"})
                if gh.status_code != 200:
                    raise RuntimeError(f"GitHub commit check returned HTTP {gh.status_code} (expected 200)")
                sha = str(gh.json().get("sha") or "")
                if not sha:
                    raise RuntimeError("GitHub commit check returned no sha")
                if sha == state.get("sha") and state.get("url"):
                    logger.info("[ComfyMirror] HuggingFace copy is current (ComfyUI master %s) — nothing to upload.", sha[:10])
                    return {"ok": True, "sha": sha, "url": state["url"], "uploaded": False}
                logger.info("[ComfyMirror] ComfyUI master changed (copy has %s, GitHub has %s) — refreshing the HuggingFace copy.",
                            str(state.get("sha") or "none")[:10], sha[:10])
                t0 = time.time()
                tb = await client.get(GITHUB_TARBALL, timeout=300.0)
                if tb.status_code != 200 or len(tb.content) < 1_000_000:
                    raise RuntimeError(f"GitHub tarball download returned HTTP {tb.status_code}, {len(tb.content)} bytes (expected 200 and several MB)")
                data = tb.content
            from backend.hf_upload import _hf_headers
            username = await _hf_username_v2()
            async with httpx.AsyncClient(timeout=30.0) as client:
                await _ensure_private_repo(client, _hf_headers(), username)
            url = await _upload_file(username, data)
            new_state = {"sha": sha, "url": url, "repo": f"{username}/{MIRROR_REPO}", "bytes": len(data), "uploaded_at": time.time()}
            _save_state(new_state)
            logger.info("[ComfyMirror] HuggingFace copy updated: %s (%.1f MB, ComfyUI master %s) in %.0f s.",
                        url, len(data) / 1e6, sha[:10], time.time() - t0)
            return {"ok": True, "sha": sha, "url": url, "uploaded": True}
        except Exception as exc:
            logger.warning("[ComfyMirror] Could not refresh the HuggingFace copy of the ComfyUI source (%s). "
                           "Pods keep using %s.", exc,
                           "the existing copy plus GitHub" if state.get("url") else "GitHub only")
            return {"ok": False, "error": str(exc)}


def refresh_in_background(reason: str) -> None:
    """Fire-and-forget refresh from async code (startup, before a launch)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    logger.info("[ComfyMirror] Background check of the ComfyUI source copy (%s).", reason)
    loop.create_task(refresh_mirror())

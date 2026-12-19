"""HuggingFace Model Hub upload — the "store in our control" solution.

USER MANDATE (2026-09-01): when a model's original URL is unreliable (it
stalled during pod setup), the user can upload it to their OWN HuggingFace
account so FUTURE pods download from a stable source. The flow is:

  1. Download the model from its original URL to a TEMP file on the local
     computer (the models are NOT stored locally — this is a transient copy).
  2. Upload that temp file to the user's HF repo (comfy-runpod-models).
  3. Delete the temp file (so it never fills the user's disk).
  4. Return the resolve URL so the app can replace the model's URL in the
     local recipe database.

HF API flow (verified pattern):
  - PUT  /api/models/<user>/<repo>/blobs/main/<filename>  (upload the bytes)
  - POST /api/models/<user>/<repo>/commits/main            (commit the blob)
  - The resolve URL is https://huggingface.co/<user>/<repo>/resolve/main/<filename>

The pod already authenticates with HF_TOKEN — the SAME token works for uploads.
All log messages are prefixed [HFUpload] and written in plain English.
"""
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import httpx

from backend.config import HF_TOKEN

logger = logging.getLogger("hf_upload")

HF_API = "https://huggingface.co/api"
HF_UPLOAD_REPO = os.getenv("HF_UPLOAD_REPO", "comfy-runpod-models").strip() or "comfy-runpod-models"


def _hf_headers() -> dict[str, str]:
    """Auth headers for the HF API. Empty dict when no token is configured."""
    if HF_TOKEN:
        return {"Authorization": f"Bearer {HF_TOKEN}"}
    return {}


async def _hf_username() -> str:
    """Return the HF username for the configured token (via /api/whoami-v2)."""
    headers = _hf_headers()
    if not headers:
        raise RuntimeError("HF_TOKEN is not configured — set it in .env to upload models to HuggingFace.")
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(f"{HF_API}/whoami-v2", headers=headers)
    if resp.status_code != 200:
        raise RuntimeError(f"HuggingFace whoami failed (HTTP {resp.status_code}) — check your HF_TOKEN.")
    data = resp.json()
    name = data.get("name") or (data.get("user") or {}).get("name")
    if not name:
        raise RuntimeError("HuggingFace whoami returned no username.")
    return str(name)


async def _ensure_repo(username: str, repo: str) -> None:
    """Create the upload repo (public, MIT) if it does not exist yet."""
    headers = _hf_headers()
    url = f"{HF_API}/models/{username}/{repo}"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code == 200:
            return  # already exists
        if resp.status_code != 404:
            logger.warning("[HFUpload] Repo check returned HTTP %d (expected 200 or 404) — continuing.", resp.status_code)
        # Create it (public, MIT license).
        create = await client.post(
            f"{HF_API}/repos/create",
            headers=headers,
            json={"type": "model", "name": repo, "private": False, "license": "mit"},
        )
        if create.status_code not in (200, 201):
            raise RuntimeError(f"Could not create HF repo '{username}/{repo}' (HTTP {create.status_code}): {create.text[:200]}")
        logger.info("[HFUpload] Created HF repo %s/%s (public, MIT).", username, repo)


async def _upload_bytes(username: str, repo: str, filename: str, data: bytes) -> str:
    """Upload raw bytes to the HF repo and return the resolve URL."""
    headers = _hf_headers()
    headers["X-Lfs-Sha256"] = _sha256(data)
    headers["X-Lfs-Size"] = str(len(data))
    blob_url = f"{HF_API}/models/{username}/{repo}/blobs/main/{filename}"
    async with httpx.AsyncClient(timeout=600.0) as client:
        resp = await client.put(blob_url, headers=headers, content=data)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"HF blob upload failed (HTTP {resp.status_code}): {resp.text[:200]}")
        # Commit the blob reference.
        commit = await client.post(
            f"{HF_API}/models/{username}/{repo}/commits/main",
            headers=headers,
            json={
                "title": f"Upload {filename}",
                "message": f"Upload {filename} (from the Comfy RunPod Dashboard)",
                "operations": [
                    {
                        "op": "add",
                        "path": filename,
                        "content": None,
                        "lfs": {
                            "sha256": _sha256(data),
                            "size": len(data),
                        },
                    }
                ],
            },
        )
        if commit.status_code not in (200, 201):
            raise RuntimeError(f"HF commit failed (HTTP {commit.status_code}): {commit.text[:200]}")
    return f"https://huggingface.co/{username}/{repo}/resolve/main/{filename}"


def _sha256(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


async def upload_model_to_hf(original_url: str, filename: str) -> dict[str, Any]:
    """Download a model from its URL to a temp file, upload to HF, clean up.

    USER MANDATE (2026-09-01): the models are NOT stored locally — this is a
    transient temp copy that is DELETED after the upload succeeds. Returns
    {"ok": True, "hf_url": ...} or {"ok": False, "error": ...}.
    """
    filename = str(filename or "").strip() or (original_url or "").rsplit("/", 1)[-1]
    if not original_url.startswith(("http://", "https://")):
        return {"ok": False, "error": "The original URL is not a real http(s) link."}
    if not HF_TOKEN:
        return {"ok": False, "error": "HF_TOKEN is not configured — set it in .env to upload models to HuggingFace."}
    tmp_path: Path | None = None
    try:
        username = await _hf_username()
        await _ensure_repo(username, HF_UPLOAD_REPO)
        # 1. Download to a temp file on the local computer.
        logger.info("[HFUpload] Downloading %s from %.120s to a temp file...", filename, original_url)
        with tempfile.NamedTemporaryFile(prefix="hf_upload_", suffix=".bin", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        async with httpx.AsyncClient(timeout=1800.0, follow_redirects=True) as client:
            with open(tmp_path, "wb") as f:
                async with client.stream("GET", original_url) as resp:
                    if resp.status_code != 200:
                        return {"ok": False, "error": f"Download from the original URL failed (HTTP {resp.status_code})."}
                    async for chunk in resp.aiter_bytes():
                        f.write(chunk)
        size_mb = round(tmp_path.stat().st_size / (1024 * 1024), 1)
        logger.info("[HFUpload] Downloaded %s (%.1f MB) — uploading to HF...", filename, size_mb)
        # 2. Upload the temp file to HF.
        data = tmp_path.read_bytes()
        hf_url = await _upload_bytes(username, HF_UPLOAD_REPO, filename, data)
        logger.info("[HFUpload] Uploaded %s -> %s", filename, hf_url)
        return {"ok": True, "hf_url": hf_url, "size_mb": size_mb}
    except Exception as exc:
        logger.error("[HFUpload] Upload FAILED for %s: %s", filename, exc)
        return {"ok": False, "error": str(exc)}
    finally:
        # 3. ALWAYS clean up the temp file so it never fills the user's disk.
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


async def upload_model_file(local_path: str, filename: str | None = None) -> dict[str, Any]:
    """Upload an EXISTING local file to HF (no download step)."""
    path = Path(local_path)
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": f"Local file not found: {local_path}"}
    if not HF_TOKEN:
        return {"ok": False, "error": "HF_TOKEN is not configured — set it in .env to upload models to HuggingFace."}
    try:
        username = await _hf_username()
        await _ensure_repo(username, HF_UPLOAD_REPO)
        name = filename or path.name
        data = path.read_bytes()
        hf_url = await _upload_bytes(username, HF_UPLOAD_REPO, name, data)
        logger.info("[HFUpload] Uploaded local file %s -> %s", path, hf_url)
        return {"ok": True, "hf_url": hf_url}
    except Exception as exc:
        logger.error("[HFUpload] Local-file upload FAILED for %s: %s", path, exc)
        return {"ok": False, "error": str(exc)}
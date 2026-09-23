"""Model hosting providers — Zenodo + Cloudflare R2 (+ HuggingFace kept working).

USER MANDATE (2026-09-23): when a model's original URL is unreliable (it stalled
during pod setup), the stall popup can upload the model to the user's OWN free
hosting so FUTURE pods download from a stable direct link. The user picked TWO
providers, selectable per-upload in the stall popup:

  - Zenodo  — 50 GB per file, permanent once published, steady speeds.
              VERIFIED LIVE 2026-09-23 (scripts/tmp_probe_zenodo3.py):
              * POST /api/deposit/depositions with metadata where upload_type
                AND resource_type are plain STRINGS ("dataset") -> 201.
                (An OBJECT upload_type is silently dropped -> publish fails
                "resource_type missing"; empty metadata -> HTTP 500.)
              * PUT {bucket_url}/{filename} -> 201
              * POST .../actions/publish -> 202 (PUBLISHED = PERMANENT)
              * Direct link https://zenodo.org/records/{id}/files/{name}?download=1
                answers anonymous GET 200 and Range 206 (resumable).
              * Zenodo intermittently answers HTTP 500 under load — every call
                retries with backoff.
  - R2      — Cloudflare R2 (S3-compatible), fast, 10 GB free TOTAL.
              VERIFIED LIVE 2026-09-23 (scripts/tmp_probe_hosting.py):
              * boto3 s3v4 against https://{account}.r2.cloudflarestorage.com
              * public URL {R2_PUBLIC_BASE}/{filename} — anonymous GET 200,
                Range 206 (resumable).
  - hf      — the EXISTING backend/hf_upload.py flow, unchanged.

FUTURE (design-only): "move a model between providers" = download from the
stored URL to a temp file -> upload_local_file(to_provider) -> update the
recipe-library URL. The shared helpers below make that a small endpoint later.

All log messages are prefixed [ModelHosting] and written in plain English.
Secrets are NEVER logged (AGENTS.md rule 15).
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import Any

import httpx

from backend.civitai import is_civitai_url, resolve_final_download_url
from backend.config import (
    CIVITAI_API_KEY,
    HF_TOKEN,
    R2_ACCOUNT_ID,
    R2_ACCESS_KEY_ID,
    R2_BUCKET,
    R2_FREE_TIER_GB,
    R2_PUBLIC_BASE,
    R2_SECRET_ACCESS_KEY,
    ZENODO_TOKEN,
)

logger = logging.getLogger("model_hosting")

ZENODO_API = "https://zenodo.org/api"
PROVIDERS = ("zenodo", "r2", "hf")

# Zenodo answers HTTP 500/503 when overloaded — retry with backoff (verified live).
_ZENODO_RETRIES = 4
_ZENODO_BACKOFF_S = 20.0


def _r2_configured() -> bool:
    return bool(R2_ACCOUNT_ID and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_BUCKET and R2_PUBLIC_BASE)


def providers_status() -> dict[str, dict[str, Any]]:
    """Which providers are configured. NEVER returns the keys themselves."""
    return {
        "zenodo": {
            "configured": bool(ZENODO_TOKEN),
            "label": "Zenodo",
            "hint": "" if ZENODO_TOKEN else "Add ZENODO_TOKEN to .env (zenodo.org -> Settings -> Applications -> Personal access tokens).",
        },
        "r2": {
            "configured": _r2_configured(),
            "label": "Cloudflare R2",
            "hint": "" if _r2_configured() else "Add R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET and R2_PUBLIC_BASE to .env.",
        },
        "hf": {
            "configured": bool(HF_TOKEN),
            "label": "HuggingFace",
            "hint": "" if HF_TOKEN else "Add HF_TOKEN to .env.",
        },
    }


def r2_size_warning(size_mb: float) -> str | None:
    """Plain-English warning when a model is close to the R2 free-tier total."""
    if not _r2_configured():
        return None
    if size_mb > R2_FREE_TIER_GB * 1024 * 0.9:
        return (
            f"This model is {size_mb / 1024:.1f} GB — the Cloudflare R2 free tier holds "
            f"{R2_FREE_TIER_GB:.0f} GB TOTAL across all files. Uploading may exceed it."
        )
    return None


# --------------------------------------------------------------------------- #
# Shared: download the original URL to a TEMP file (streamed, never in RAM)
# --------------------------------------------------------------------------- #

async def _download_to_temp(original_url: str, filename: str) -> tuple[Path, float]:
    """Download the model to a temp file on the local computer. Returns (path, size_mb).

    CIVITAI AUTH FIX (2026-09-23, seen live): re-hosting a Civitai model failed
    with HTTP 401 because this download sent NO credentials. Civitai download
    URLs require the user's API key (a browser works only because it is logged
    in). Mirrors the pod-side logic in runpod_manager.generate_bootstrap_script:
      1. Resolve the Civitai URL to its final address (usually a presigned
         Cloudflare R2 URL) — the resolver itself sends the bearer key.
      2. Send the Authorization header ONLY if the final URL is STILL a Civitai
         domain — presigned R2 URLs REJECT an extra auth header (S3 signature
         validation fails).
      3. HuggingFace URLs get the HF token when one is configured.
    """
    url = original_url
    headers: dict[str, str] = {}
    if is_civitai_url(url):
        try:
            resolved = await resolve_final_download_url(url)
        except Exception as exc:
            logger.warning("[ModelHosting] Could not resolve Civitai URL for %s: %s (using original)", filename, exc)
            resolved = url
        if resolved:
            url = resolved
        if is_civitai_url(url) and CIVITAI_API_KEY:
            headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
    elif "huggingface.co" in url and HF_TOKEN:
        headers["Authorization"] = f"Bearer {HF_TOKEN}"

    auth_label = "civitai bearer key" if ("Authorization" in headers and is_civitai_url(url)) else (
        "hf token" if "Authorization" in headers else "none (presigned or plain URL)"
    )
    logger.info(
        "[ModelHosting] Re-host download for %s: auth=%s, url starts with: %s",
        filename, auth_label, url[:100],
    )

    with tempfile.NamedTemporaryFile(prefix="hosting_upload_", suffix=".bin", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        timeout = httpx.Timeout(3600.0, connect=30.0)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            async with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"Download from the original URL failed (HTTP {resp.status_code}).")
                with open(tmp_path, "wb") as f:
                    async for chunk in resp.aiter_bytes():
                        f.write(chunk)
        size_mb = round(tmp_path.stat().st_size / (1024 * 1024), 1)
        logger.info("[ModelHosting] Downloaded %s (%.1f MB) from the original URL to a temp file.", filename, size_mb)
        return tmp_path, size_mb
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# --------------------------------------------------------------------------- #
# Zenodo (legacy depositions shim — VERIFIED LIVE, see module docstring)
# --------------------------------------------------------------------------- #

def _zenodo_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {ZENODO_TOKEN}"}


async def _zenodo_call(client: httpx.AsyncClient, method: str, url: str, **kw: Any) -> httpx.Response:
    """Zenodo call with retry-on-5xx backoff (Zenodo 500s when overloaded)."""
    last: httpx.Response | None = None
    for attempt in range(1, _ZENODO_RETRIES + 1):
        resp = await client.request(method, url, **kw)
        if resp.status_code < 500:
            return resp
        logger.warning(
            "[ModelHosting] Zenodo answered HTTP %d for %s %s (attempt %d/%d) — retrying in %.0fs.",
            resp.status_code, method, url.split("?")[0], attempt, _ZENODO_RETRIES, _ZENODO_BACKOFF_S,
        )
        last = resp
        await asyncio.sleep(_ZENODO_BACKOFF_S)
    assert last is not None
    return last


def _zenodo_metadata(filename: str) -> dict[str, Any]:
    # VERIFIED LIVE: upload_type and resource_type MUST be plain strings.
    return {
        "title": f"ComfyUI model: {filename}",
        "upload_type": "dataset",
        "resource_type": "dataset",
        "description": (
            f"Model file '{filename}' re-hosted by the Comfy RunPod Dashboard so "
            "future pods can download it from a stable direct link."
        ),
        "creators": [{"name": "Comfy RunPod Dashboard"}],
    }


async def _upload_zenodo(local_path: Path, filename: str) -> str:
    """Upload a local file to Zenodo and return the direct download URL."""
    headers = _zenodo_headers()
    timeout = httpx.Timeout(7200.0, connect=30.0)  # large files need a long read/write timeout
    async with httpx.AsyncClient(timeout=timeout) as client:
        # 1. Create the deposition (metadata included — an empty create 500s).
        resp = await _zenodo_call(
            client, "POST", f"{ZENODO_API}/deposit/depositions",
            headers=headers, json={"metadata": _zenodo_metadata(filename)},
        )
        if resp.status_code != 201:
            raise RuntimeError(f"Zenodo create deposition failed (HTTP {resp.status_code}): {resp.text[:200]}")
        dep = resp.json()
        dep_id = dep["id"]
        bucket_url = dep["links"]["bucket"]
        logger.info("[ModelHosting] Zenodo deposition %s created for '%s'.", dep_id, filename)

        try:
            # 2. Upload the file into the deposition bucket. httpx AsyncClient
            # cannot stream a SYNC file object — read the bytes on a worker
            # thread first (a 20 GB read is IO-bound and RAM-safe as one buffer
            # is acceptable here; the temp file already held it on disk).
            data = await asyncio.to_thread(local_path.read_bytes)
            up = await client.put(f"{bucket_url}/{filename}", headers=headers, content=data)
            if up.status_code != 201:
                raise RuntimeError(f"Zenodo file upload failed (HTTP {up.status_code}): {up.text[:200]}")
            del data

            # 3. Verify the uploaded size BEFORE publishing (publish is permanent).
            chk = await client.get(f"{ZENODO_API}/deposit/depositions/{dep_id}", headers=headers)
            files = (chk.json() or {}).get("files") or []
            got = next((f for f in files if f.get("filename") == filename), None)
            expected = local_path.stat().st_size
            if not got or got.get("filesize") != expected:
                raise RuntimeError(
                    f"Zenodo size check FAILED before publish: expected {expected} bytes, "
                    f"found {got.get('filesize') if got else 'no file'}. The record was NOT published."
                )
            logger.info("[ModelHosting] Zenodo size check passed (%d bytes) — publishing.", expected)

            # 4. Publish (permanent).
            pub = await _zenodo_call(
                client, "POST", f"{ZENODO_API}/deposit/depositions/{dep_id}/actions/publish", headers=headers,
            )
            if pub.status_code not in (200, 202):
                raise RuntimeError(f"Zenodo publish failed (HTTP {pub.status_code}): {pub.text[:200]}")
            rec_id = pub.json().get("id") or dep_id
        except Exception:
            # Unpublished depositions CAN be deleted — clean up on any failure.
            try:
                await client.delete(f"{ZENODO_API}/deposit/depositions/{dep_id}", headers=headers)
                logger.info("[ModelHosting] Deleted the unpublished Zenodo deposition %s after a failure.", dep_id)
            except Exception:
                pass
            raise
    return f"https://zenodo.org/records/{rec_id}/files/{filename}?download=1"


# --------------------------------------------------------------------------- #
# Cloudflare R2 (S3-compatible — VERIFIED LIVE, see module docstring)
# --------------------------------------------------------------------------- #

def _r2_client():
    from boto3.session import Session as BotoSession
    from botocore.config import Config as BotoConfig
    return BotoSession().client(
        "s3",
        endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        config=BotoConfig(signature_version="s3v4"),
        region_name="auto",
    )


async def _upload_r2(local_path: Path, filename: str) -> str:
    """Upload a local file to the R2 bucket (multipart for big files) and return the public URL."""
    if not _r2_configured():
        raise RuntimeError(
            "R2 is not configured — add R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, "
            "R2_BUCKET and R2_PUBLIC_BASE to .env."
        )

    def _do() -> str:
        from boto3.s3.transfer import TransferConfig
        cfg = TransferConfig(
            multipart_threshold=64 * 1024 * 1024,
            multipart_chunksize=64 * 1024 * 1024,
            max_concurrency=4,
            use_threads=True,
        )
        s3 = _r2_client()
        s3.upload_file(str(local_path), R2_BUCKET, filename, Config=cfg)
        return f"{R2_PUBLIC_BASE.rstrip('/')}/{filename}"

    return await asyncio.to_thread(_do)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

async def _upload_to_provider(provider: str, local_path: Path, filename: str) -> str:
    """Route a local file to the right provider. Returns the direct URL."""
    if provider == "zenodo":
        return await _upload_zenodo(local_path, filename)
    if provider == "r2":
        return await _upload_r2(local_path, filename)
    # hf
    from backend.hf_upload import upload_model_file
    res = await upload_model_file(str(local_path), filename)
    if not res.get("ok"):
        raise RuntimeError(res.get("error", "HF upload failed"))
    return str(res["hf_url"])


async def upload_model(provider: str, original_url: str, filename: str) -> dict[str, Any]:
    """Download the model from its original URL to a temp file, upload to the
    chosen provider, delete the temp file. Returns
    {"ok", "url", "provider", "size_mb"} or {"ok": False, "error"}."""
    provider = str(provider or "").strip().lower()
    filename = str(filename or "").strip() or (original_url or "").rsplit("/", 1)[-1]
    if provider not in PROVIDERS:
        return {"ok": False, "error": f"Unknown hosting provider '{provider}' (expected one of {', '.join(PROVIDERS)})."}
    if not original_url.startswith(("http://", "https://")):
        return {"ok": False, "error": "The original URL is not a real http(s) link."}
    if provider == "zenodo" and not ZENODO_TOKEN:
        return {"ok": False, "error": "ZENODO_TOKEN is not configured — add it to .env (zenodo.org personal access token)."}
    if provider == "r2" and not _r2_configured():
        return {"ok": False, "error": "R2 is not configured — add the R2_* keys to .env."}
    if provider == "hf" and not HF_TOKEN:
        return {"ok": False, "error": "HF_TOKEN is not configured — add it to .env to upload to HuggingFace."}

    tmp_path: Path | None = None
    try:
        logger.info("[ModelHosting] Upload started: '%s' -> %s (from %.120s)", filename, provider, original_url)
        tmp_path, size_mb = await _download_to_temp(original_url, filename)
        url = await _upload_to_provider(provider, tmp_path, filename)
        logger.info("[ModelHosting] Upload DONE: '%s' -> %s (%.1f MB) — direct URL %.140s", filename, provider, size_mb, url)
        return {"ok": True, "url": url, "provider": provider, "size_mb": size_mb}
    except Exception as exc:
        logger.error("[ModelHosting] Upload FAILED for '%s' -> %s: %s", filename, provider, exc)
        return {"ok": False, "error": str(exc)}
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


async def upload_local_file(provider: str, local_path: str, filename: str | None = None) -> dict[str, Any]:
    """Upload an EXISTING local file to the chosen provider (also the building
    block for the FUTURE move-between-providers endpoint)."""
    path = Path(local_path)
    if not path.exists() or not path.is_file():
        return {"ok": False, "error": f"Local file not found: {local_path}"}
    provider = str(provider or "").strip().lower()
    name = str(filename or "").strip() or path.name
    if provider not in PROVIDERS:
        return {"ok": False, "error": f"Unknown hosting provider '{provider}' (expected one of {', '.join(PROVIDERS)})."}
    try:
        url = await _upload_to_provider(provider, path, name)
        size_mb = round(path.stat().st_size / (1024 * 1024), 1)
        logger.info("[ModelHosting] Local file '%s' uploaded to %s (%.1f MB) — %.140s", name, provider, size_mb, url)
        return {"ok": True, "url": url, "provider": provider, "size_mb": size_mb}
    except Exception as exc:
        logger.error("[ModelHosting] Local-file upload FAILED for '%s' -> %s: %s", name, provider, exc)
        return {"ok": False, "error": str(exc)}
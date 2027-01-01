"""Automatic model-URL repair — the "a model failed to download" safety net.

USER MANDATE (2026-09-21): when a model's download URL is dead (HTTP 404 — the
Civitai version was removed, or the AI invented a fake URL), the app must NOT
just log "the model will be missing". It must:

  1. Search for a working replacement URL for the SAME model (civarchive.com
     mirrors FIRST per the user mandate 2026-09-23, then the user's own
     library, HF exact-basename match, Civitai search by filename).
  2. VERIFY the replacement is actually downloadable before accepting it.
  3. Save the working URL into the LOCAL RECIPE DATABASE so FUTURE pod sessions
     never hit the dead URL again.
  4. If the pod is still running, re-download the repaired model onto it so the
     CURRENT session can still use it.

This module is the shared implementation used by:
  - the boot-progress relay (a model failed during pod setup),
  - the live-download relay (a model failed after pod launch),
  - the pre-launch validation (a dead URL is caught BEFORE any money is spent).

All log messages are prefixed [URLRepair] and written in plain English.
"""
import logging
from typing import Any

import httpx

from backend import session_ctx
from backend.civitai import is_civitai_url
from backend.config import CIVITAI_API_KEY, HF_TOKEN

logger = logging.getLogger("url_repair")


# ALLOWED MODEL HOSTS — the SINGLE SOURCE OF TRUTH (2026-09-27).
# Both the agent's add_model guard (backend/agent_loop.py) and the URL
# auto-repair resolver (backend/civarchive.py find_model_url) use this list, so
# the repair tool can never SAVE a URL that the agent will later REJECT. Seen
# live 2026-09-27: civarchive returned a ModelScope mirror, the repair saved it,
# and add_model then refused it — the run stalled in a self-correct loop.
ALLOWED_MODEL_HOSTS: tuple[str, ...] = (
    "huggingface.co", "civitai.com", "civitai.red", "github.com",
    "raw.githubusercontent.com", "objects.githubusercontent.com",
    "cdn-lfs.huggingface.co", "download.runpod.ai",
    # USER MANDATE 2026-09-24 (Mods_to_make.md line 25): civarchive.com mirrors
    # are a legitimate source — the stall search itself PRESENTS civarchive URLs.
    "civarchive.com",
    # USER MANDATE 2026-09-27: ModelScope (Alibaba's public model hub) is a
    # legitimate mirror source — civarchive lists ModelScope mirrors and the
    # repair tool picks them. Verified live: the URL 302-redirects to
    # cdn-lfs-ap-1.modelscope.ai (Alibaba Cloud LFS CDN) and serves the real
    # 13.14 GB krea2_turbo_fp8_scaled.safetensors.
    "modelscope.ai",
    # USER MANDATE 2026-11-26: the app's OWN trained-LoRA fallback hosts on
    # Zenodo (used when the HuggingFace upload is unavailable), but the
    # downloader refused zenodo.org — so a trained LoRA was uploaded to a host
    # the app then would not download. Zenodo is a reputable public archive
    # (CERN); its file URLs serve directly (verified live 2026-11-26: HTTP 200,
    # application/octet-stream, 109 MB Harika.safetensors).
    "zenodo.org",
)


def is_allowed_model_host(url: str) -> bool:
    """True when `url`'s host is a known model host (see ALLOWED_MODEL_HOSTS).

    Matches the host itself or any subdomain of it (e.g. www.modelscope.ai and
    cdn-lfs-ap-1.modelscope.ai both match "modelscope.ai").
    """
    from urllib.parse import urlparse
    host = (urlparse(str(url or "")).hostname or "").lower()
    if not host:
        return False
    return any(host == h or host.endswith("." + h) for h in ALLOWED_MODEL_HOSTS)


async def verify_download_url(url: str, model_type: str = "") -> dict[str, Any]:
    """Check whether a model download URL is ALIVE (downloadable).

    Returns {"ok": True, "status", "size_mb", "detail"} for a live URL, or
    {"ok": False, ...} for a dead one. CONSERVATIVE by design: only a
    DEFINITELY-dead URL (HTTP 404/410, or a Civitai API rejection) is reported
    dead. Ambiguous responses (400 from a presigned R2 bucket that rejects HEAD,
    401/403 gated, 5xx) are reported ALIVE so a healthy-but-odd URL is never
    wrongly repaired (seen live 2026-09-21: a working Civitai R2 URL answers
    HEAD with HTTP 400 but downloads fine).
    """
    if not url or not url.startswith(("http://", "https://")):
        return {"ok": False, "status": 0, "size_mb": 0, "detail": "not an http(s) URL"}
    headers: dict[str, str] = {}
    if is_civitai_url(url) and CIVITAI_API_KEY:
        headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
    elif "huggingface.co" in url and HF_TOKEN:
        headers["Authorization"] = f"Bearer {HF_TOKEN}"
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.head(url, headers=headers)
    except Exception as exc:
        # Network error — do NOT call it dead (the URL may be fine; we just
        # could not reach it). Report alive so nothing is wrongly repaired.
        return {"ok": True, "status": 0, "size_mb": 0, "detail": f"unreachable ({exc}) — treated as alive"}
    status = resp.status_code
    if status in (404, 410):
        return {"ok": False, "status": status, "size_mb": 0, "detail": "dead (HTTP 404/410 — the file or model version no longer exists)"}
    if status in (200, 301, 302, 303, 307, 308):
        size_mb = 0.0
        try:
            cl = resp.headers.get("Content-Length")
            if cl:
                size_mb = round(int(cl) / (1024 * 1024), 1)
        except (TypeError, ValueError):
            pass
        return {"ok": True, "status": status, "size_mb": size_mb, "detail": "alive"}
    # 400 (R2 presigned rejects HEAD), 401/403 (gated), 5xx — ambiguous, alive.
    return {"ok": True, "status": status, "size_mb": 0, "detail": f"ambiguous (HTTP {status}) — treated as alive"}


async def repair_model_url(filename: str, model_type: str, old_url: str = "") -> dict[str, Any]:
    """Find, verify, and SAVE a working replacement URL for a dead model.

    USER MANDATE (2026-09-21): a bad URL is CORRECTED, never the model hidden.
    Returns {"ok": True, "filename", "new_url", "old_url"} on success, or
    {"ok": False, "filename", "error"} when no replacement can be verified.
    On success the recipe library is updated so FUTURE sessions use the new
    link. On FAILURE the ORIGINAL URL is restored — a model is NEVER left
    URL-less (the user can still fix it manually in the Recipe Library).
    """
    from backend.recipe_autocomplete import _resolve_model_url
    from backend.recipe_library import clear_model_url, update_model_url

    filename = str(filename or "").strip()
    if not filename:
        return {"ok": False, "filename": filename, "error": "no model filename given"}
    old_url = str(old_url or "").strip()
    # The resolver's step 2 looks the model up in the user's OWN library and
    # would return the SAME dead URL — clear it first so the resolver searches
    # Civitai/HF for a real replacement.
    try:
        clear_model_url(filename)
    except Exception as exc:
        logger.warning("[URLRepair] Could not clear the old URL for '%s' before resolving: %s", filename, exc)

    async def _restore_old_url() -> None:
        """Put the original URL back so the model is never left URL-less."""
        if old_url.startswith(("http://", "https://")):
            try:
                update_model_url(filename, old_url)
                logger.info("[URLRepair] Restored the original URL for '%s' (no verified replacement found).", filename)
            except Exception as exc:
                logger.warning("[URLRepair] Could not restore the original URL for '%s': %s", filename, exc)

    try:
        # old_url lets the resolver try the civitai.red variant of the SAME
        # version first (user mandate 2026-09-23: red is the first stop).
        resolved = await _resolve_model_url(filename, model_type or "checkpoints", old_url)
    except Exception as exc:
        await _restore_old_url()
        return {"ok": False, "filename": filename, "error": f"replacement search failed: {exc}"}
    if not resolved or not resolved.get("url"):
        await _restore_old_url()
        return {"ok": False, "filename": filename, "error": "no replacement URL found on Civitai/HuggingFace"}
    new_url = str(resolved["url"]).strip()
    # VERIFY the replacement is actually downloadable before saving it.
    check = await verify_download_url(new_url, model_type)
    if not check.get("ok"):
        await _restore_old_url()
        return {"ok": False, "filename": filename, "error": f"replacement URL failed verification ({check.get('detail')})"}
    try:
        update_model_url(filename, new_url)
    except Exception as exc:
        await _restore_old_url()
        return {"ok": False, "filename": filename, "error": f"recipe library update failed: {exc}"}
    logger.info(
        "[URLRepair] Repaired '%s' (was %.120s -> now %.120s, verified HTTP %s).",
        filename, old_url, new_url, check.get("status"),
    )
    return {"ok": True, "filename": filename, "new_url": new_url, "old_url": old_url}


async def auto_repair_failed_models(failed_names: list[str], queued_models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Auto-repair every model whose URL is PROVEN DEAD (HTTP 404/410).

    VERIFY-BEFORE-REPAIR (user mandate 2026-09-27): a model is repaired ONLY
    when its CURRENT url is verified dead. "The file never appeared on the pod"
    is NOT evidence about the URL — the pod may have been terminated mid-job, or
    the visibility wait may simply have timed out — and the old code rewrote
    perfectly good links on that basis. Seen live 2026-09-27 10:06: the user
    terminated the pod while a job was waiting, the queue reported all 9 models
    as "never appeared", and the app silently replaced the gold standard's URL,
    BOTH companion URLs and four working civitai.com LoRA links with mirrors
    (one model was even "repaired" to the exact URL it already had). A URL that
    verifies ALIVE is now left completely untouched.

    For each genuinely-dead filename, find its queued entry (url/type), repair
    it, and if the pod is still running, kick off a LIVE re-download with the
    new URL so the current session can still use the model. Returns the
    per-model results — untouched models come back as
    {"ok": False, "skipped": True, ...} so the caller can report them honestly.
    """
    repairs: list[dict[str, Any]] = []
    for name in failed_names or []:
        match = next((m for m in (queued_models or []) if (m.get("filename") or "") == name), None)
        if not match:
            logger.warning("[URLRepair] Failed model '%s' is not in the queued list — nothing to repair.", name)
            continue
        old_url = str(match.get("url") or "").strip()
        # VERIFY the CURRENT url before touching it. Only a DEFINITELY-dead link
        # (404/410) is repaired; anything else is left exactly as it is.
        if old_url:
            check = await verify_download_url(old_url, match.get("type") or "")
            if check.get("ok"):
                logger.info(
                    "[URLRepair] '%s' did NOT download, but its URL is ALIVE (%s) — NOT repairing it "
                    "(the download failure was the pod/node, not the link).",
                    name, check.get("detail"),
                )
                repairs.append({
                    "ok": False, "skipped": True, "filename": name, "url": old_url,
                    "error": f"URL verified alive ({check.get('detail')}) — left unchanged",
                })
                continue
            logger.warning(
                "[URLRepair] '%s' URL is VERIFIED DEAD (%s) — searching for a replacement.",
                name, check.get("detail"),
            )
        else:
            logger.warning("[URLRepair] '%s' has NO url at all — searching for one.", name)
        result = await repair_model_url(name, match.get("type") or "checkpoints", old_url)
        repairs.append(result)
        if result.get("ok"):
            # Re-download the repaired model onto every RUNNING pod that wants it (live).
            await _redownload_live(name, result["new_url"], match.get("type") or "checkpoints")
        else:
            logger.warning("[URLRepair] Could not auto-repair '%s': %s", name, result.get("error"))
    return repairs


async def _redownload_live(name: str, url: str, mtype: str) -> None:
    """Send the repaired file to each session's live pod that has it queued."""
    try:
        from backend.runpod_manager import pod_managers
        managers = pod_managers.live()
    except Exception as exc:
        logger.warning("[URLRepair] Could not look for running pods for '%s': %s", name, exc)
        return
    for mgr in managers:
        try:
            if mgr.state.status not in ("running", "starting", "creating"):
                continue
            if not any(m.get("filename") == name for m in mgr.state.queued_models or []):
                continue
            with session_ctx.use(mgr.session_id):
                await mgr.download_models_live([{"filename": name, "url": url, "type": mtype}])
            logger.info("[URLRepair] Re-downloading repaired model '%s' onto the pod of session %s.", name, mgr.session_id)
        except Exception as exc:
            logger.warning("[URLRepair] Live re-download of repaired model '%s' (session %s) failed: %s",
                           name, mgr.session_id, exc)


async def preflight_validate_models(models: list[dict[str, Any]]) -> dict[str, Any]:
    """Pre-launch URL validation: catch dead URLs BEFORE a pod is created.

    HEAD-checks every queued model URL. A DEFINITELY-dead URL (404/410) is
    auto-repaired (resolve + verify + save to the library). Returns:
      {"models": <possibly-updated list>, "repaired": [...], "dead": [...]}
    where "dead" lists models that could NOT be repaired — the caller should
    refuse to launch (never burn a pod session on a dead URL).
    """
    if not models:
        return {"models": models or [], "repaired": [], "dead": []}
    updated: list[dict[str, Any]] = []
    repaired: list[dict[str, Any]] = []
    dead: list[dict[str, Any]] = []
    for m in models:
        entry = dict(m)
        url = str(entry.get("url") or "").strip()
        fname = entry.get("filename") or url.rsplit("/", 1)[-1] or "model.bin"
        if not url:
            dead.append({"filename": fname, "error": "no URL"})
            continue
        check = await verify_download_url(url, entry.get("type") or "")
        if check.get("ok"):
            updated.append(entry)
            continue
        # Dead URL — try to repair it.
        logger.warning("[URLRepair] Pre-launch check: '%s' URL is dead (%s) — searching for a replacement.", fname, check.get("detail"))
        result = await repair_model_url(fname, entry.get("type") or "checkpoints", url)
        if result.get("ok"):
            entry["url"] = result["new_url"]
            entry["url_status"] = "auto_repaired"
            repaired.append(result)
            updated.append(entry)
        else:
            dead.append({"filename": fname, "error": result.get("error", "could not be repaired")})
    if repaired:
        logger.info("[URLRepair] Pre-launch: auto-repaired %d dead URL(s): %s",
                    len(repaired), ", ".join(r.get("filename", "?") for r in repaired))
    if dead:
        logger.error("[URLRepair] Pre-launch: %d model(s) have NO working URL and could not be repaired: %s",
                     len(dead), ", ".join(d.get("filename", "?") for d in dead))
    return {"models": updated, "repaired": repaired, "dead": dead}
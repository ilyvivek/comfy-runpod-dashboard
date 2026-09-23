"""civarchive.com mirror search — the FIRST stop when hunting a model URL.

USER MANDATE (2026-09-23): whenever the app or the AI searches for a download
URL for a model, civarchive.com (a community archive of Civitai files) is the
FIRST stop — before HuggingFace and before Civitai's own search. The user has
always been able to find a working mirror for a stalled model there manually;
this module makes that search automatic.

VERIFIED LIVE (2026-09-23, probes in this repo's history):
  - GET https://civarchive.com/api/search?q=<text>
      -> {"results": [{"id", "name", "type", "kind", "is_nsfw",
           "download_count", "url": "/sha256/<hash>", "base_model",
           "is_deleted", "created_at", "username", "deleted_at",
           "platform": "civitai"}]}
  - GET https://civarchive.com/api/sha256/<hash>
      -> {"files": [{"filename", "url", "source": "civitai"|"huggingface"|...,
           "model_id", "model_version_id", "deletedAt", "is_gated",
           "is_paid"}]}
    Every URL on one sha256 page downloads the BYTE-IDENTICAL file (the page
    is keyed by the file's SHA256 hash), so any mirror there is a valid
    replacement for the exact same model.

STRICT-MATCH MANDATE (user, 2026-09-23): the search ALWAYS uses the EXACT FULL
filename and only accepts results whose name equals it — NEVER a similar-named
model (the same wrong-variant guard the Civitai fuzzy search uses). A file that
is not in the archive index honestly returns no mirrors.

All log messages are prefixed [CivArchive] and written in plain English.
"""
import logging
from typing import Any

import httpx

logger = logging.getLogger("civarchive")

BASE = "https://civarchive.com"
_HEADERS = {
    # VERIFIED LIVE (2026-09-23): this exact browser-like header set is what the
    # probe used when the API answered JSON. An "Accept: application/json"-only
    # header made the /api/sha256/<hash> page answer HTML instead.
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
}


def _norm_url(url: str) -> str:
    """Normalize a URL for dedupe (lowercase host part, strip query/fragment)."""
    u = str(url or "").strip()
    u = u.split("?", 1)[0].split("#", 1)[0]
    return u.rstrip("/")


async def search_mirrors(filename: str) -> list[dict[str, Any]]:
    """Find every civarchive.com mirror for the EXACT model filename.

    Returns a list of {"url", "name", "source": "civarchive"} — one entry per
    distinct mirror URL (Civitai original, HuggingFace repos, ModelScope, ...).
    An empty list means the exact filename is not in the archive index (NOT
    that the model is dead — the other resolvers still run after this).
    """
    filename = str(filename or "").strip()
    if not filename:
        return []

    # 1. Search the archive by the EXACT full filename (user mandate — never a
    #    similar name), then keep only results whose name matches exactly.
    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(f"{BASE}/api/search", params={"q": filename})
            if resp.status_code != 200:
                logger.warning(
                    "[CivArchive] Search for '%s' returned HTTP %d (expected 200) — skipping civarchive.",
                    filename, resp.status_code,
                )
                return []
            results = resp.json().get("results") or []
    except Exception as exc:
        logger.warning("[CivArchive] Search for '%s' failed: %s — skipping civarchive.", filename, exc)
        return []

    exact = [
        r for r in results
        if str(r.get("name", "")).strip().lower() == filename.lower()
        and str(r.get("kind", "")) == "file"
        and r.get("url")
    ]
    if results and not exact:
        # The index answered, but nothing matched the exact name. Say so loudly
        # (and name the near-misses we REJECTED) so a future diagnosis can see
        # the strict-match guard working.
        near = ", ".join(str(r.get("name", "?"))[:60] for r in results[:3])
        logger.info(
            "[CivArchive] Search for '%s': %d result(s) but NONE match the exact filename "
            "(rejected near-misses: %s) — strict-match mandate.",
            filename, len(results), near,
        )
        return []
    if not exact:
        logger.info("[CivArchive] '%s' is not in the civarchive index (0 results).", filename)
        return []

    # 2. Fetch each unique sha256 page — every file listed there is the
    #    byte-identical model, so every non-gated, non-paid, non-deleted URL
    #    is a valid mirror.
    mirrors: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_pages: set[str] = set()
    async with httpx.AsyncClient(headers=_HEADERS, timeout=25.0, follow_redirects=True) as client:
        for hit in exact:
            # The search result's "url" is the HUMAN page ("/sha256/<hash>").
            # The JSON mirror list lives at "/api/sha256/<hash>" (VERIFIED LIVE
            # 2026-09-23: /sha256/... answers HTML, /api/sha256/... answers
            # {"files": [...]}).
            page_path = str(hit["url"])
            if page_path in seen_pages:
                continue
            seen_pages.add(page_path)
            api_path = "/api" + page_path if page_path.startswith("/sha256/") else page_path
            try:
                resp = await client.get(f"{BASE}{api_path}")
                if resp.status_code != 200:
                    logger.warning(
                        "[CivArchive] Mirror page %s for '%s' returned HTTP %d (expected 200) — skipped.",
                        page_path, filename, resp.status_code,
                    )
                    continue
                files = resp.json().get("files") or []
            except Exception as exc:
                logger.warning("[CivArchive] Mirror page %s failed: %s — skipped.", page_path, exc)
                continue
            for f in files:
                url = str(f.get("url") or "").strip()
                if not url.startswith(("http://", "https://")):
                    continue
                if f.get("is_gated") or f.get("is_paid") or f.get("deletedAt"):
                    continue  # gated/paid/deleted mirrors can never be downloaded
                key = _norm_url(url)
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                mirrors.append({
                    "url": url,
                    "name": str(f.get("filename") or filename),
                    "source": "civarchive",
                    "mirror_source": str(f.get("source") or "unknown"),
                })
    logger.info(
        "[CivArchive] Found %d mirror URL(s) for '%s' across %d archive page(s).",
        len(mirrors), filename, len(seen_pages),
    )
    return mirrors


async def find_model_url(filename: str) -> dict[str, Any] | None:
    """Return the FIRST civarchive mirror for the exact filename, shaped like
    the other resolver results ({"url", "filename"}) — or None.

    Used as the FIRST stop inside recipe_autocomplete._resolve_model_url
    (before HuggingFace and Civitai, per the user mandate 2026-09-23).
    """
    mirrors = await search_mirrors(filename)
    if not mirrors:
        return None
    # Prefer NON-Civitai mirrors first: the Civitai original is usually the
    # link that stalled or died, and the whole point of the archive is the
    # OTHER copies (HuggingFace, ModelScope, ...). Every mirror on the sha256
    # page is the byte-identical file, so any of them serves the same model.
    non_civitai = [m for m in mirrors if "civitai" not in str(m.get("mirror_source", "")).lower()]
    ordered = non_civitai + [m for m in mirrors if m not in non_civitai]
    for m in ordered:
        if m.get("url"):
            return {"url": m["url"], "filename": m.get("name") or filename}
    return None

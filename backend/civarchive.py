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
    mirrors = await _collect_mirrors(exact, filename)
    logger.info(
        "[CivArchive] Found %d mirror URL(s) for '%s' across %d archive page(s).",
        len(mirrors), filename, len({m.get("page") for m in mirrors} or set()),
    )
    return mirrors


def _name_query(filename: str) -> str:
    """Derive a human model-name search query from a model filename.

    NAME-BASED FALLBACK (user mandate 2026-09-24, Mods_to_make.md line 3):
    the strict exact-filename search misses models whose archive listing uses
    a different name (seen live: 'realismByStableYogi_v30INT8FP8Extended_3215326'
    is not in the index, but the model IS there under its human name). This
    strips the extension, version markers (v25, FP8, INT8, Turbo, ...), and
    trailing numeric ids, splits camelCase into words, and joins the rest.
    """
    import re
    base = str(filename or "").strip()
    # Drop the extension.
    base = re.sub(r"\.(safetensors|ckpt|pt|gguf|sft)$", "", base, flags=re.IGNORECASE)
    # Split camelCase boundaries: realismByStableYogi -> realism By Stable Yogi.
    base = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", base)
    # Split on separators.
    tokens = re.split(r"[\s_\-]+", base)
    keep: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if not tok:
            continue
        # Version/quant markers and anything containing a digit are dropped.
        if any(ch.isdigit() for ch in tok):
            continue
        if low in {"fp8", "fp16", "int8", "turbo", "extended", "convrot", "scaled",
                   "bf16", "pruned", "safetensors", "v", "final", "fix", "epoch"}:
            continue
        keep.append(tok)
    return " ".join(keep).strip()


def _name_matches(result_name: str, query: str) -> bool:
    """True when the archive result's name contains EVERY query word (order-free).

    This is deliberately tighter than a plain substring check but looser than
    the exact-filename mandate — it catches 'Realism By Stable Yogi Krea2'
    for the query 'realism by stable yogi' while still rejecting unrelated
    models that merely share one word.
    """
    import re
    name = re.sub(r"[\s_\-]+", " ", str(result_name or "")).lower()
    words = [w.lower() for w in query.split() if w]
    if not words:
        return False
    return all(w in name for w in words)


async def _collect_mirrors(hits: list[dict[str, Any]], filename: str) -> list[dict[str, Any]]:
    """Fetch every unique sha256 page from `hits` and return its mirror URLs.

    Every file listed on one sha256 page is the byte-identical model, so every
    non-gated, non-paid, non-deleted URL is a valid mirror. Shared by the
    exact-filename search and the name-based fallback search.
    """
    mirrors: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_pages: set[str] = set()
    async with httpx.AsyncClient(headers=_HEADERS, timeout=25.0, follow_redirects=True) as client:
        for hit in hits:
            # The search result's "url" is the HUMAN page ("/sha256/<hash>").
            # The JSON mirror list lives at "/api/sha256/<hash>" (VERIFIED LIVE
            # 2026-09-23: /sha256/... answers HTML, /api/sha256/... answers
            # {"files": [...]}).
            page_path = str(hit.get("url") or "")
            if not page_path or page_path in seen_pages:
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
                    "page": page_path,
                })
    return mirrors


async def search_mirrors_by_name(filename: str) -> list[dict[str, Any]]:
    """NAME-BASED mirror search (user mandate 2026-09-24, Mods_to_make.md line 3).

    When the EXACT-filename search finds nothing, search the archive by the
    model's HUMAN name (derived from the filename) and return every mirror on
    every matching sha256 page. Each result carries "match": "name" so the
    caller can label it — a name match may be a DIFFERENT version of the same
    model family, so the user decides (the stall popup shows every candidate
    with its source; nothing is auto-applied).
    """
    filename = str(filename or "").strip()
    if not filename:
        return []
    query = _name_query(filename)
    if not query:
        logger.info("[CivArchive] Name fallback for '%s': no usable name tokens — skipped.", filename)
        return []
    try:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(f"{BASE}/api/search", params={"q": query})
            if resp.status_code != 200:
                logger.warning(
                    "[CivArchive] Name search for '%s' (query '%s') returned HTTP %d (expected 200) — skipped.",
                    filename, query, resp.status_code,
                )
                return []
            results = resp.json().get("results") or []
    except Exception as exc:
        logger.warning("[CivArchive] Name search for '%s' failed: %s — skipping.", filename, exc)
        return []
    matched = [r for r in results if r.get("url") and _name_matches(str(r.get("name", "")), query)]
    if not matched:
        logger.info(
            "[CivArchive] Name fallback for '%s' (query '%s'): %d result(s), none matched the name words.",
            filename, query, len(results),
        )
        return []
    mirrors = await _collect_mirrors(matched, filename)
    for m in mirrors:
        m["match"] = "name"
    logger.info(
        "[CivArchive] Name fallback for '%s' (query '%s'): %d matching page(s) -> %d mirror URL(s).",
        filename, query, len(matched), len(mirrors),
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
    # HOST FILTER (2026-09-27): only return a mirror on a host the agent's
    # add_model guard ACCEPTS (the shared ALLOWED_MODEL_HOSTS list), so the
    # repair tool never SAVES a URL the agent will later REJECT. Seen live
    # 2026-09-27: a ModelScope mirror was saved here, then refused by add_model,
    # stalling the run. A disallowed mirror is skipped; the resolver then falls
    # through to HuggingFace / Civitai.
    from backend.url_repair import is_allowed_model_host
    for m in ordered:
        if m.get("url") and is_allowed_model_host(m["url"]):
            return {"url": m["url"], "filename": m.get("name") or filename}
    return None

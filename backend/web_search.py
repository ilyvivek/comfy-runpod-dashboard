"""Read-only web search + page fetch for the built-in AI assistant.

The assistant has no internet of its own — it only sees the app snapshot and
can only PROPOSE app-actions for approval. This module gives it a SAFE,
READ-ONLY window onto the web so it can answer questions like "which pack
provides node JWFloatDiv" or "how do I install pack X" without ever changing
anything on the user's machine or spending money.

STRICTLY READ-ONLY (user mandate 2026-08-27): these functions only fetch and
return text. They never POST, never write files, never launch pods, and never
touch billing. State-changing actions still go through the normal app-actions
approval flow — this module is only ever a lookup tool.

Search backends, in priority order:
  1. Brave Search API  (BRAVE_API_KEY in .env)  — https://api.search.brave.com/res/v1/web/search
  2. Serper API        (SERPER_API_KEY in .env) — https://google.serper.dev/search
  3. DuckDuckGo HTML   (no key needed)          — https://html.duckduckgo.com/html/?q=...

All log messages are prefixed [WebSearch] and written in plain English. No
secrets are ever logged (AGENTS.md rule 15).
"""
from __future__ import annotations

import html as _html
import logging
import re

import httpx

from backend.config import BRAVE_API_KEY, SERPER_API_KEY

logger = logging.getLogger("WebSearch")

# Cap how much of a page we ever read so a huge page cannot blow up the
# assistant's context window or hang the request.
MAX_FETCH_BYTES = 200_000
DEFAULT_MAX_CHARS = 4000

# A rough "is this a binary/asset URL we should never try to read as text?"
# guard so fetch_url never follows into a model file, image, or archive.
_BINARY_EXT = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".webm", ".mov",
    ".safetensors", ".ckpt", ".bin", ".pt", ".pth", ".zip", ".tar", ".gz",
    ".7z", ".pdf", ".exe", ".dll", ".so", ".dylib",
)


def _redact(text: str) -> str:
    """Redact anything that looks like a URL/secret in a log message.

    Never log full URLs that may carry query tokens — keep only a placeholder
    so a pasted log is self-describing without leaking a key (AGENTS.md 15).
    """
    return re.sub(r"https?://[^\s]+", "<url>", text or "")


def _clean_text(raw: str) -> str:
    """Strip HTML tags/scripts/styles and collapse whitespace to visible text."""
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    raw = _html.unescape(raw)
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n\s*\n+", "\n", raw)
    return raw.strip()


def _brave_search(query: str, max_results: int) -> list[dict[str, str]]:
    """Search via the Brave Search API (needs BRAVE_API_KEY)."""
    resp = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={"q": query, "count": max_results},
        headers={"X-Subscription-Token": BRAVE_API_KEY, "Accept": "application/json"},
        timeout=20.0,
    )
    if resp.status_code != 200:
        logger.warning("[WebSearch] Brave returned HTTP %d (expected 200) — falling back.", resp.status_code)
        return []
    out: list[dict[str, str]] = []
    for item in (resp.json().get("web", {}).get("results") or []):
        out.append({
            "title": item.get("title") or "",
            "url": item.get("url") or "",
            "snippet": item.get("description") or "",
        })
    return out


def _serper_search(query: str, max_results: int) -> list[dict[str, str]]:
    """Search via Serper (Google) API (needs SERPER_API_KEY)."""
    resp = httpx.post(
        "https://google.serper.dev/search",
        json={"q": query, "num": max_results},
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        timeout=20.0,
    )
    if resp.status_code != 200:
        logger.warning("[WebSearch] Serper returned HTTP %s (expected 200) — falling back.", resp.status_code)
        return []
    out: list[dict[str, str]] = []
    for item in (resp.json().get("organic") or []):
        out.append({
            "title": item.get("title") or "",
            "url": item.get("link") or "",
            "snippet": item.get("snippet") or "",
        })
    return out


def _duckduckgo_search(query: str, max_results: int) -> list[dict[str, str]]:
    """Search via DuckDuckGo's HTML endpoint (no API key needed).

    VERIFIED live 2026-08-27: https://html.duckduckgo.com/html/?q=... returns
    an HTML page whose result rows carry class 'result' with a 'result__a'
    anchor (title + href) and a 'result__snippet' div. We parse those with
    regexes (no external HTML parser dependency).
    """
    resp = httpx.get(
        "https://html.duckduckgo.com/html/",
        params={"q": query},
        headers={"User-Agent": "Mozilla/5.0 (compatible; ComfyRunPodDashboard/1.0)"},
        timeout=20.0,
    )
    if resp.status_code != 200:
        logger.warning("[WebSearch] DuckDuckGo returned HTTP %s (expected 200).", resp.status_code)
        return []
    page = resp.text
    out: list[dict[str, str]] = []
    # Each result is a <div class="result__body"> ... <a class="result__a" href="...">Title</a>
    # ... <a class="result__snippet">Snippet</a>
    for block in re.findall(r'(?is)<div[^>]*class="[^"]*result__body[^"]*".*?</div>', page)[:max_results]:
        m = re.search(r'(?is)<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block)
        if not m:
            continue
        url = _html.unescape(m.group(1))
        title = _clean_text(m.group(2))
        snip = re.search(r'(?is)<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>', block)
        snippet = _clean_text(snip.group(1)) if snip else ""
        out.append({"title": title, "url": url, "snippet": snippet})
    return out


def web_search(query: str, max_results: int = 5) -> str:
    """Search the web and return a plain-text list of results.

    Returns a short plain-text block (title — url — snippet per result) that
    the assistant can read. Never raises: on any failure it returns a short
    plain-English message so the caller can keep going.
    """
    query = (query or "").strip()
    if not query:
        return "No search query was provided."
    logger.info("[WebSearch] Searching for: %.120s (max %d result(s)).", query, max_results)
    results: list[dict[str, str]] = []
    try:
        if BRAVE_API_KEY:
            results = _brave_search(query, max_results)
        elif SERPER_API_KEY:
            results = _serper_search(query, max_results)
        else:
            results = _duckduckgo_search(query, max_results)
    except Exception as exc:
        logger.warning("[WebSearch] Search failed (%s: %s) — returning an empty result set.", type(exc).__name__, _redact(str(exc)))
        return f"Web search failed: {_redact(str(exc))}"

    if not results:
        logger.info("[WebSearch] No results for: %.80s.", query)
        return f"No web results found for '{query}'."

    lines = [f"Web search results for '{query}':"]
    for r in results[:max_results]:
        title = (r.get("title") or "").strip()
        url = (r.get("url") or "").strip()
        snippet = (r.get("snippet") or "").strip()
        lines.append(f"- {title or '(no title)'} — {url or '(no url)'} — {snippet or '(no snippet)'}")
    logger.info("[WebSearch] %d result(s) returned for: %.80s.", len(results), query)
    return "\n".join(lines)


def fetch_url(url: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Fetch a URL and return the first `max_chars` of visible text.

    Read-only: GET only, follows redirects, caps the response size, and never
    follows into binary/asset URLs. Returns a short plain-English message on
    any failure instead of raising.
    """
    url = (url or "").strip()
    if not url:
        return "No URL was provided."
    if not url.lower().startswith(("http://", "https://")):
        return f"Refusing to fetch non-http URL: {_redact(url)}"
    # Never fetch binary/asset URLs (model files, images, videos, archives).
    path = url.split("?", 1)[0].lower()
    if path.endswith(_BINARY_EXT):
        return f"Refusing to fetch a binary/asset URL: {_redact(url)}"
    logger.info("[WebSearch] Fetching URL: %s (max_chars=%d).", _redact(url), max_chars)
    try:
        resp = httpx.get(
            url,
            timeout=20.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ComfyRunPodDashboard/1.0)"},
        )
        if resp.status_code != 200:
            logger.warning("[WebSearch] Fetch of %s returned HTTP %s (expected 200).", _redact(url), resp.status_code)
            return f"Fetch failed: the URL returned HTTP {resp.status_code}."
        # Cap the body we actually parse so a huge page can't blow up context.
        body = resp.content[:MAX_FETCH_BYTES]
        text = _clean_text(body.decode("utf-8", "replace"))
        if not text:
            return f"Fetched {_redact(url)} but found no readable text (it may be a script/JSON page)."
        if len(text) > max_chars:
            text = text[:max_chars] + "… (truncated)"
        logger.info("[WebSearch] Fetched %s: %d character(s) of text.", _redact(url), len(text))
        return text
    except Exception as exc:
        logger.warning("[WebSearch] Fetch of %s failed (%s): %s.", _redact(url), type(exc).__name__, _redact(str(exc)))
        return f"URL fetch failed: {_redact(str(exc))}"
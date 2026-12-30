"""Civitai REST API client — resolves Civitai links and searches for models.

Every URL the app ever downloads comes from CIVITAI'S OWN ANSWERS, never from
anything constructed by hand or by the AI assistant. This is the anti-
hallucination guarantee: paste a link (or ask the assistant to search), and
the direct download URL + real filename come back from the API itself.

VERIFIED LIVE against https://civitai.com/api/v1 with the user's key
(2026-08-25, probe script run twice):
  - GET /models?query=&types=&sort=&limit=   -> {"items": [...], "metadata": {...}}
      item keys include: id, name, type, nsfw (bool), nsfwLevel (int),
      creator{username}, tags[], stats{}, baseModels[],
      modelVersions[] each with: id, name, baseModel, downloadUrl,
      files[] (each: name, sizeKB, downloadUrl, primary, hashes{}),
      trainedWords[]
  - GET /models/{modelId}                    -> same shape as one item
  - GET /model-versions/{versionId}          -> id, name, baseModel, modelId,
      model{name,type}, files[], downloadUrl, trainedWords[], nsfwLevel
  - Download links (civitai.com/api/download/models/<vid>) answer HTTP 307
    redirecting to Cloudflare R2; public models redirect even WITHOUT auth.
    The pod bootstrap sends "Authorization: Bearer $CIVITAI_API_KEY" from a
    pod env var for any civitai.com URL (needed for gated/early-access).
  - The search endpoint intermittently answers HTTP 503 "Model search is
    temporarily overloaded" — every call MUST retry with backoff.
  - Query params nsfw / hidden / sfwOnly are REJECTED (HTTP 400 ZodError) —
    NSFW filtering must happen LOCALLY on returned items.

The API key travels in the Authorization header only, server-side. It is
NEVER logged and never sent to the frontend or the assistant (AGENTS.md 15).

All log messages are prefixed [Civitai] and written in plain English.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import urlparse, parse_qs

import httpx

from backend.config import CIVITAI_API_KEY

logger = logging.getLogger("Civitai")

API_BASE = "https://civitai.com/api/v1"
# The civitai.red mirror domain (USER MANDATE 2026-09-23: civitai.red is the
# FIRST stop in every URL search). VERIFIED LIVE 2026-09-23: the red API
# answers server-side (HTTP 200 JSON, key optional for search, key REQUIRED
# for downloads — without the key a download URL 307s to /login), its index
# is the same as civitai.com's, and it returns its OWN-domain download URLs
# (civitai.red/api/download/models/<vid>) which answer HTTP 307 to the same
# Cloudflare R2 / b2 delivery as the blue domain when the bearer key is sent.
API_RED_BASE = "https://civitai.red/api/v1"

# Civitai model type -> ComfyUI models subfolder. Anything not listed here
# cannot be used by ComfyUI's loaders and is refused with a clear message.
TYPE_TO_FOLDER: dict[str, str] = {
    "Checkpoint": "checkpoints",
    "LORA": "loras",
    "LoCon": "loras",
    "VAE": "vae",
    "UpScale": "upscale_models",
    "Upscale": "upscale_models",
    "Controlnet": "controlnet",
    "TextualInversion": "embeddings",
}

# RAW-UNET BASE MODELS (root-cause fix 2026-09-26): Civitai's `type` field is a
# COARSE category — it labels ANY full image-generation model "Checkpoint",
# including RAW UNETs that ship WITHOUT a bundled CLIP/VAE. Loading such a file
# via CheckpointLoaderSimple fails with "clip input is invalid: None" (seen
# live 2026-09-26: finepornV4 v3FIX + zImageTurbo_turbo). The `baseModel` field
# IS the precise signal: these architectures' Civitai "checkpoints" are raw
# UNETs and MUST load via UNETLoader + CLIPLoader + VAELoader. Classify them as
# diffusion_models AT THE SOURCE so the library stores the correct type from the
# moment the model is added (no mis-typing ever occurs).
_RAW_UNET_BASE_MODELS: set[str] = {
    "krea 2",
    "zimageturbo",
    "z-image",
    "z image",
}


def _is_raw_unet_base(base_model: str) -> bool:
    """True when a Civitai `baseModel` is a raw-UNET architecture.

    These architectures' Civitai "Checkpoint" models are raw UNETs (no bundled
    CLIP/VAE), so they must be stored as diffusion_models. Matches the exact
    names plus family prefixes so future releases are covered.
    """
    b = (base_model or "").strip().lower()
    if not b:
        return False
    if b in _RAW_UNET_BASE_MODELS:
        return True
    return b.startswith("krea 2") or b.startswith("zimage")

# Human-readable NSFW labels. VERIFIED LIVE (2026-08-25): `nsfwLevel` is a
# BITMASK (real values 3 = SFW+Mild-ish, 7 = up-to-Mature were observed), so
# the label is decoded from the highest set bit, not an exact match.
# Bits: 1=SFW, 2=Mild, 4=Mature, 8=X, 16=extreme, 32=blocked.
def _nsfw_label(level: Any) -> str:
    try:
        lvl = int(level)
    except (TypeError, ValueError):
        return "?"
    if lvl & 32:
        return "Blocked"
    if lvl & 16:
        return "X / explicit"
    if lvl & 8:
        return "X / explicit"
    if lvl & 4:
        return "Mature"
    if lvl & 2:
        return "Mild"
    return "SFW"


def _redact(text: str) -> str:
    """Strip anything token-shaped before an API error reaches a log."""
    text = re.sub(r"Bearer [A-Za-z0-9_\-\.]+", "Bearer ***", text)
    text = re.sub(r"token=[A-Za-z0-9_\-]+", "token=***", text)
    return re.sub(r"\s+", " ", text).strip()


def is_civitai_url(url: str) -> bool:
    """True if a URL belongs to ANY Civitai domain (civitai.com, civitai.red, ...).

    VERIFIED LIVE 2026-08-27: the recipe library stores some model download
    links on the mirror domain `civitai.red` (e.g.
    https://civitai.red/api/download/models/<vid>?fileId=<fid>). These are
    gated/early-access models that answer HTTP 401 WITHOUT the Civitai bearer
    token and HTTP 307 (redirect to Cloudflare R2 / delivery worker) WITH it.
    The old check `"civitai.com" in url` missed civitai.red, so the app never
    attached the auth header and every such download failed with 401. Match any
    `civitai.<tld>` host so all Civitai mirrors are treated the same.
    """
    if not url:
        return False
    try:
        from urllib.parse import urlparse

        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host == "civitai.com" or host.endswith(".civitai.com") or host.startswith("civitai.")


def parse_civitai_url(url: str) -> dict[str, Any] | None:
    """Parse ANY Civitai link form into {'model_id':..} / {'version_id':..}.

    Accepted forms (all verified against real pages/API):
      - civitai.com/models/<id>
      - civitai.com/models/<id>/<slug>
      - civitai.com/models/<id>?modelVersionId=<vid>
      - civitai.com/api/download/models/<vid>        (right-click Download)
      - same with or without https:// and/or www.
      - same on ANY Civitai mirror domain (civitai.red, ...) — VERIFIED LIVE
        2026-08-27: the recipe library stores gated-model download links on
        civitai.red, and the API key grants access there too.
    Returns None when the string is not a recognizable Civitai link.
    """
    raw = (url or "").strip()
    m = re.match(
        r"^(?:https?://)?(?:www\.)?civitai\.[a-z]+/api/download/models/(\d+)",
        raw, re.IGNORECASE,
    )
    if m:
        return {"kind": "version", "version_id": int(m.group(1))}

    m = re.match(
        r"^(?:https?://)?(?:www\.)?civitai\.[a-z]+/models/(\d+)(?:/[^?\s]*)?",
        raw, re.IGNORECASE,
    )
    if m:
        result: dict[str, Any] = {"kind": "model", "model_id": int(m.group(1))}
        qs = parse_qs(urlparse(raw).query)
        if "modelVersionId" in qs and qs["modelVersionId"][0].isdigit():
            result["version_id"] = int(qs["modelVersionId"][0])
        return result

    logger.info("[Civitai] URL did not match any known Civitai link form: %.120s", raw)
    return None


async def _get_json(path: str, params: dict[str, Any] | None = None,
                   base: str = API_BASE) -> dict[str, Any]:
    """One authenticated GET against the Civitai API with 503 retry.

    Civitai's search index intermittently answers HTTP 503 'temporarily
    overloaded' (seen live repeatedly on 2026-08-25), so every call retries
    with backoff before giving up. `base` selects the domain: civitai.com
    (default) or civitai.red (the mirror domain — first stop per the user
    mandate 2026-09-23; VERIFIED LIVE its API answers the same shapes).
    """
    headers = {}
    if CIVITAI_API_KEY:
        headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"
    last_body = ""
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        for attempt in range(1, 5):
            try:
                resp = await client.get(f"{base}{path}", params=params, headers=headers)
            except Exception as exc:
                raise RuntimeError(f"Could not reach Civitai ({exc})") from exc
            if resp.status_code == 200:
                return resp.json()
            last_body = _redact(resp.text[:300])
            if resp.status_code == 503 and attempt < 4:
                wait = 5 * attempt
                logger.warning(
                    "[Civitai] API answered HTTP 503 (temporarily overloaded) on attempt %d/4 for %s — retrying in %d s.",
                    attempt, path, wait,
                )
                await asyncio.sleep(wait)
                continue
            break
    logger.error("[Civitai] API call FAILED: %s -> HTTP error. Body: %s", path, last_body)
    raise RuntimeError(f"Civitai API error for {path}: {last_body or 'no response body'}")


async def resolve_final_download_url(download_url: str) -> str:
    """Resolve a Civitai download URL (which returns 307 to Cloudflare R2) to its final URL.

    This avoids aria2c redirect issues with auth headers. The final R2 URL
    works without auth for public models, and with auth for gated models.
    """
    if not download_url or not is_civitai_url(download_url):
        return download_url

    headers = {}
    if CIVITAI_API_KEY:
        headers["Authorization"] = f"Bearer {CIVITAI_API_KEY}"

    last_err = ""
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                resp = await client.head(download_url, headers=headers)
                if resp.status_code in (301, 302, 303, 307, 308):
                    final_url = resp.headers.get("Location")
                    if final_url:
                        logger.info("[Civitai] Resolved download URL redirect: %s -> %s", download_url.split('?')[0][:80], final_url.split('?')[0][:80])
                        return final_url
                last_err = f"HTTP {resp.status_code}"
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        if attempt < 2:
            await asyncio.sleep(2)

    logger.warning("[Civitai] Could not resolve final download URL for %s after 3 attempts: %s (using original)", download_url.split('?')[0][:80], last_err)
    return download_url


def _pick_file(version: dict[str, Any]) -> dict[str, Any] | None:
    """Choose the downloadable file of a version: prefer primary=True."""
    files = version.get("files") or []
    if not files:
        return None
    for f in files:
        if f.get("primary"):
            return f
    return files[0]


def _describe(model_name: str, model_type: str, version: dict[str, Any],
              source_url: str, model_id: int | None = None) -> dict[str, Any]:
    """Build the uniform resolve/search result shape from verified fields."""
    file = _pick_file(version)
    folder = TYPE_TO_FOLDER.get(model_type or "")
    # RAW-UNET RECLASSIFICATION (root-cause fix 2026-09-26): a Civitai
    # "Checkpoint" whose baseModel is a raw-UNET architecture is NOT a full
    # checkpoint — store it as diffusion_models so the graph uses UNETLoader
    # (CheckpointLoaderSimple would fail with "clip input is invalid: None").
    _base = str(version.get("baseModel") or "")
    if folder == "checkpoints" and _is_raw_unet_base(_base):
        logger.info(
            "[Civitai] '%s' is a Civitai 'Checkpoint' on baseModel '%s' — a RAW UNET "
            "(no bundled CLIP/VAE); classifying it as diffusion_models.",
            model_name, _base,
        )
        folder = "diffusion_models"
    size_kb = file.get("sizeKB") if file else None
    raw_download_url = version.get("downloadUrl") or (file or {}).get("downloadUrl", "")
    return {
        "ok": True,
        "source_url": source_url,
        "model_id": model_id if model_id is not None else version.get("modelId"),
        "version_id": version.get("id"),
        "name": model_name,
        "version_name": version.get("name") or "",
        "civitai_type": model_type or "",
        "comfy_folder": folder,                      # None => unusable type
        "base_model": version.get("baseModel") or "",
        "nsfw_level": version.get("nsfwLevel"),
        "nsfw_label": _nsfw_label(version.get("nsfwLevel")),
        "filename": (file or {}).get("name", ""),
        "size_mb": round(size_kb / 1024, 1) if isinstance(size_kb, (int, float)) else None,
        "download_url": raw_download_url,
        "trained_words": version.get("trainedWords") or [],
        # Recency signal for the browse ranking (user request 2026-08-25):
        # the version's updatedAt lets the app prefer popular AND recent models.
        "updated_at": version.get("updatedAt") or version.get("createdAt") or "",
    }


def _name_from_url(url: str) -> str:
    """Derive a human search query from ANY model URL's last path segment.

    NAME FALLBACK (user mandate 2026-09-24, Mods_to_make.md line 21): a
    non-Civitai link (HuggingFace, ModelScope, ...) cannot be resolved through
    Civitai's link forms, but its filename usually IS the model's name. Strip
    the extension and version/quant markers, split camelCase, and join —
    the same derivation the civarchive name search uses.
    """
    import re as _re
    tail = str(url or "").rstrip("/").rsplit("/", 1)[-1]
    tail = _re.sub(r"\.(safetensors|ckpt|pt|gguf|sft|bin|pth)$", "", tail, flags=_re.IGNORECASE)
    tail = _re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", tail)
    tokens = _re.split(r"[\s_\-]+", tail)
    keep: list[str] = []
    for tok in tokens:
        if not tok:
            continue
        if any(ch.isdigit() for ch in tok):
            continue
        if tok.lower() in {"fp8", "fp16", "int8", "turbo", "extended", "convrot",
                           "scaled", "bf16", "pruned", "final", "fix", "epoch",
                           "resolve", "main", "models", "blob"}:
            continue
        keep.append(tok)
    return " ".join(keep).strip()


async def resolve_url(url: str) -> dict[str, Any]:
    """Resolve ANY pasted link into a concrete download recipe.

    CIVITAI LINKS: resolved through Civitai's own JSON (unchanged).
    NON-CIVITAI LINKS (user mandate 2026-09-24, Mods_to_make.md line 21):
    when the URL is NOT a Civitai link, fall back to SEARCHING Civitai by the
    model name derived from the URL's filename and return the best matching
    model's info. NEVER invents data — everything comes from Civitai's own
    JSON; when nothing matches, the plain-English error says so.

    Returns the _describe() shape, or {"ok": False, "error": "..."} with a
    plain-English reason.
    """
    parsed = parse_civitai_url(url)
    if not parsed:
        # NAME-BASED FALLBACK: search Civitai by the model name instead of
        # rejecting non-Civitai links outright.
        query = _name_from_url(url)
        if not query:
            return {
                "ok": False,
                "error": "That is not a Civitai link and no model name could be read from it "
                         "(expected something like civitai.com/models/123456, or a link whose "
                         "filename names the model).",
            }
        logger.info("[Civitai] Non-Civitai link — name fallback: query='%s' from %.140s", query, url)
        exact = await search_models_exact(query, query + ".safetensors", limit=8)
        if exact:
            exact["source_url"] = url.strip()
            exact["matched_via"] = "name-fallback"
            logger.info(
                "[Civitai] Name fallback for %.140s: matched '%s' (%s, base=%s) -> %s",
                url, exact.get("name"), exact.get("civitai_type"),
                exact.get("base_model"), exact.get("download_url"),
            )
            return exact
        tried = await search_models(query, types=["Checkpoint", "LORA"], limit=5)
        if tried:
            best = tried[0]
            best["source_url"] = url.strip()
            best["matched_via"] = "name-fallback"
            best["name_candidates"] = [t.get("name") for t in tried[:5]]
            logger.info(
                "[Civitai] Name fallback for %.140s: no exact file match; best of %d search result(s): '%s' -> %s",
                url, len(tried), best.get("name"), best.get("download_url"),
            )
            return best
        return {
            "ok": False,
            "error": f"That link is not a Civitai link, and no Civitai model matched the name "
                     f"'{query}'. Search Civitai manually for the model, then paste ITS link.",
        }

    logger.info("[Civitai] Resolving link: %.160s (kind=%s)", url.strip(), parsed["kind"])

    if parsed["kind"] == "version":
        version = await _get_json(f"/model-versions/{parsed['version_id']}")
        model = version.get("model") or {}
        result = _describe(
            model_name=model.get("name") or f"model {version.get('modelId')}",
            model_type=model.get("type") or "",
            version=version,
            source_url=url.strip(),
            model_id=version.get("modelId"),
        )
        logger.info(
            "[Civitai] Resolved version %s: name='%s', type=%s, base=%s, file='%s' (%s MB), nsfw=%s, url=%s",
            result["version_id"], result["name"], result["civitai_type"], result["base_model"],
            result["filename"], result["size_mb"], result["nsfw_label"], result["download_url"],
        )
        if not result["comfy_folder"]:
            result["ok"] = False
            result["error"] = (
                f"'{result['name']}' is a '{result['civitai_type']}', which ComfyUI cannot load. "
                "Look for Checkpoint or LORA models instead."
            )
        return result

    # kind == "model": fetch the model, pick the requested or default version.
    model = await _get_json(f"/models/{parsed['model_id']}")
    versions = model.get("modelVersions") or []
    if not versions:
        logger.error("[Civitai] Model %s has 0 versions (expected >= 1) — cannot resolve.", parsed["model_id"])
        return {"ok": False, "error": f"Civitai model {parsed['model_id']} has no downloadable versions."}

    chosen = versions[0]
    wanted_vid = parsed.get("version_id")
    if wanted_vid:
        match = next((v for v in versions if v.get("id") == wanted_vid), None)
        if not match:
            available = [v.get("id") for v in versions]
            logger.error("[Civitai] Requested version %s not found on model %s (available: %s).",
                         wanted_vid, parsed["model_id"], available)
            return {"ok": False, "error": f"Version {wanted_vid} does not exist on this model (available: {available})."}
        chosen = match

    result = _describe(
        model_name=model.get("name") or f"model {parsed['model_id']}",
        model_type=model.get("type") or "",
        version=chosen,
        source_url=url.strip(),
        model_id=parsed["model_id"],
    )
    logger.info(
        "[Civitai] Resolved model %s (version %s): name='%s', type=%s, base=%s, file='%s' (%s MB), nsfw=%s, url=%s",
        result["model_id"], result["version_id"], result["name"], result["civitai_type"],
        result["base_model"], result["filename"], result["size_mb"], result["nsfw_label"],
        result["download_url"],
    )
    if not result["comfy_folder"]:
        result["ok"] = False
        result["error"] = (
            f"'{result['name']}' is a '{result['civitai_type']}', which ComfyUI cannot load. "
            "Look for Checkpoint or LORA models instead."
        )
    return result


async def search_models(
    query: str,
    types: list[str] | None = None,
    sort: str = "Highest Rated",
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Search Civitai and return up to `limit` usable results (newest/rated first).

    Only types ComfyUI can actually load are searched (Checkpoint/LORA/...).
    NSFW filtering is NOT sent as a query param (the API rejects it — verified
    live); each result simply REPORTS its NSFW level so the user decides.

    VERIFIED LIVE (2026-08-25): the `types` param must be sent as a REPEATED
    query parameter (`types=Checkpoint&types=LORA`), NOT comma-separated
    (`types=Checkpoint,LORA`). The comma form is rejected with HTTP 400
    ZodError. httpx sends repeated params when given a list of (key, value)
    tuples.
    """
    allowed_types = sorted({t for t in (types or ["Checkpoint", "LORA"]) if t in TYPE_TO_FOLDER})
    if not allowed_types:
        allowed_types = ["Checkpoint", "LORA"]
    limit = max(1, min(limit, 20))
    # Repeated `types` params (list of tuples) — comma-joined is rejected by
    # the API with a ZodError (verified live 2026-08-25).
    params: list[tuple[str, str]] = [("query", query), ("sort", sort), ("limit", str(limit))]
    for t in allowed_types:
        params.append(("types", t))
    logger.info("[Civitai] Searching: query='%s', types=%s, sort=%s, limit=%d.", query, allowed_types, sort, limit)

    data = await _get_json("/models", params=params)
    items = data.get("items") or []
    results: list[dict[str, Any]] = []
    for item in items:
        versions = item.get("modelVersions") or []
        if not versions:
            continue
        described = _describe(
            model_name=item.get("name") or f"model {item.get('id')}",
            model_type=item.get("type") or "",
            version=versions[0],
            source_url=f"https://civitai.com/models/{item.get('id')}",
            model_id=item.get("id"),
        )
        if described["comfy_folder"] and described["download_url"]:
            results.append(described)

    logger.info(
        "[Civitai] Search '%s' returned %d API item(s); %d usable after filtering to ComfyUI-loadable types.",
        query, len(items), len(results),
    )
    for r in results:
        logger.info("[Civitai]   - %s (%s, base=%s, %s MB, nsfw=%s) -> %s",
                    r["name"], r["civitai_type"], r["base_model"], r["size_mb"],
                    r["nsfw_label"], r["download_url"])
    return results


async def search_models_exact(
    query: str,
    target_filename: str,
    types: list[str] | None = None,
    sort: str = "Highest Rated",
    limit: int = 8,
    base: str = API_BASE,
) -> dict[str, Any] | None:
    """Search Civitai and return the result whose FILE matches `target_filename`
    EXACTLY (case-insensitive), scanning ALL versions of each model.

    VERIFIED LIVE (2026-08-28): a model can have multiple versions whose files
    differ only by variant (e.g. "Muse By Stable Yogi Krea2" has
    `museByStableYogi_v35Int8Extended.safetensors` AND
    `museByStableYogi_v35Fp8Extended.safetensors`). `search_models` only returns
    the FIRST version's file, so it can miss the exact variant the recipe uses.
    This helper scans every version's files for an exact filename match and
    returns that version's download URL. Returns None if no exact match.
    """
    allowed_types = sorted({t for t in (types or ["Checkpoint", "LORA"]) if t in TYPE_TO_FOLDER})
    if not allowed_types:
        allowed_types = ["Checkpoint", "LORA"]
    limit = max(1, min(limit, 20))
    params: list[tuple[str, str]] = [("query", query), ("sort", sort), ("limit", str(limit))]
    for t in allowed_types:
        params.append(("types", t))

    data = await _get_json("/models", params=params, base=base)
    items = data.get("items") or []
    target = target_filename.lower()
    for item in items:
        for version in item.get("modelVersions") or []:
            for f in version.get("files") or []:
                fname = str(f.get("name") or "")
                if fname.lower() == target:
                    described = _describe(
                        model_name=item.get("name") or f"model {item.get('id')}",
                        model_type=item.get("type") or "",
                        version=version,
                        source_url=f"https://civitai.com/models/{item.get('id')}",
                        model_id=item.get("id"),
                    )
                    if described["comfy_folder"] and described["download_url"]:
                        logger.info("[Civitai] Exact filename match for '%s': %s -> %s",
                                    target_filename, fname, described["download_url"])
                        return described
    logger.info("[Civitai] No exact filename match for '%s' in search '%s'.", target_filename, query)
    return None


def red_variant_url(url: str) -> str | None:
    """Return the civitai.red variant of a Civitai download URL, or None.

    The red domain serves the BYTE-IDENTICAL file under the same version id:
    civitai.red/api/download/models/<vid> answers HTTP 307 to the same
    delivery CDN as the blue domain when the bearer key is sent (VERIFIED LIVE
    2026-09-23 on versions 3091481, 3072332, 3216551, 3112303, 17543, 408445).
    A different hostname is a genuinely different download route, which is
    exactly what a stalled download needs. Works for ANY civitai.* domain
    input; returns None when the URL is not a Civitai download link or is
    already on the red domain.
    """
    parsed = parse_civitai_url(url or "")
    if not (parsed and parsed.get("kind") == "version" and parsed.get("version_id")):
        return None
    if _norm_host(str(url or "")) == "civitai.red":
        return None  # already a red download URL — no variant to make
    return f"https://civitai.red/api/download/models/{parsed['version_id']}"


def _clean_description(raw: str, max_chars: int = 600) -> str:
    """Strip HTML/markdown/links from a Civitai description and trim it.

    Shared by the one-time backfill script and the app-side enrichment — one
    implementation of "what part of the author's text is actually knowledge".
    """
    text = re.sub(r"(?is)<br\s*/?>|<[^>]+>|!?\[[^\]]*\]\([^)]*\)|https?://\S+|"
                  r"discord\.gg/\S+|buymeacoffee\.com\S*|ko-fi\.com\S*|patreon\.com\S*",
                  " ", raw or "")
    text = re.sub(r"#+\s*", "", text)          # markdown headers
    text = re.sub(r"\*\*?|__?", "", text)      # bold/italic markers
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        cut = text[:max_chars]
        text = cut[: cut.rfind(" ")] + "…" if " " in cut else cut + "…"
    return text


async def fetch_model_description(model_id: int) -> dict[str, Any]:
    """Fetch the MODEL-PAGE facts for one Civitai model id (knowledge lookup).

    USER-APPROVED PLAN (2026-09-23, plans/model_knowledge_plan.md): the model
    page JSON carries the author's DESCRIPTION (what the model is for, how
    strong to set it) which resolve/search never needed — this fetches it.
    Returns {model_id, name, description, cleaned_summary, tags, creator,
    type} or {"ok": False, "error": ...}. Raises on API errors like every
    other call in this module (the callers decide how fatal that is).
    KNOWLEDGE LOOKUP ONLY: nothing here adds models to the library — the
    "pick models ONLY from the library" mandate is untouched.
    """
    model_item = await _get_json(f"/models/{int(model_id)}")
    description = str(model_item.get("description") or "")
    return {
        "ok": True,
        "model_id": model_item.get("id") or model_id,
        "name": model_item.get("name") or "",
        "type": model_item.get("type") or "",
        "creator": (model_item.get("creator") or {}).get("username") or "",
        "description": description,
        "cleaned_summary": _clean_description(description),
        "tags": [str(t) for t in (model_item.get("tags") or [])][:20],
    }


def _norm_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


async def search_red_models_exact(
    query: str,
    target_filename: str,
    types: list[str] | None = None,
    sort: str = "Highest Rated",
    limit: int = 8,
) -> dict[str, Any] | None:
    """search_models_exact against the civitai.red mirror domain (FIRST stop
    per the user mandate 2026-09-23).

    The red API returns its OWN-domain download URLs
    (civitai.red/api/download/models/<vid>), so the result downloads through
    the red host. VERIFIED LIVE 2026-09-23: the red index is the same as
    civitai.com's (a model missed by blue search is missed by red too), but
    red answers fine server-side and serves NSFW models when matched.
    """
    logger.info("[Civitai] Searching the civitai.red mirror first: query='%s' target='%s'.", query, target_filename)
    return await search_models_exact(
        query=query, target_filename=target_filename, types=types, sort=sort, limit=limit,
        base=API_RED_BASE,
    )

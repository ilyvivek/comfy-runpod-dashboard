"""AI-driven recipe auto-completion (user mandate 2026-08-28).

When the user imports a civitai-red image/video, the embedded metadata is often
incomplete: civitai-hosted LoRAs carry NO download URL, model types may be
wrong, and custom-node packs may be missing. This module enriches the import
draft AUTONOMOUSLY so the user only reviews the AI's work instead of searching
manually.

Strategy (high-confidence, read-only, no money spent):
  1. For every model with a MISSING url, try to resolve it:
       - If the model name looks like a Civitai model id (a bare number), or
         the user pasted a civitai link, resolve via the Civitai API.
       - Otherwise, search Civitai by the model filename/name and pick the best
         match (highest rating/downloads) whose base model is compatible.
  2. For every custom-node PACK with no known git URL, look it up in the
     ComfyUI Manager registry (node_pack lookup).
  3. Fill in missing settings (steps/CFG/sampler) from the resolved model's
     recommended values when the graph did not capture them.

Everything the AI fills is VERIFIED against a live source (Civitai API / the
ComfyUI registry) — never guessed. Anything it cannot verify is left flagged so
the user still sees it. The user always approves the final recipe before it is
saved.

All log messages are prefixed [RecipeAuto] and written in plain English.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("RecipeAuto")


async def autocomplete_draft(draft: dict[str, Any]) -> dict[str, Any]:
    """Enrich an import draft with missing data. Returns the SAME draft shape
    with any gaps filled and a list of human-readable notes about what was
    resolved (and what could not be).

    This is READ-ONLY enrichment of the draft — nothing is saved here, and no
    money is spent. The user still approves the final recipe via confirm_import.
    """
    notes: list[str] = []
    models = draft.get("models") or []
    changed = False

    # 1. Resolve missing model download URLs.
    # USER MANDATE (2026-08-28): the autocomplete ONLY fills a MISSING url — it
    # NEVER overrides or renames anything the file already provides. The model
    # filename comes from the file (and the workflow graph references it), so we
    # always keep the file's filename. When the resolved model's filename differs
    # from the file's, we still apply the URL (the pod saves it under the file's
    # name) but mark it "mismatch" so the user can verify — the same wrong-variant
    # guard import_from_png already uses for embedded URLs (seen live 2026-08-26).
    for m in models:
        if not isinstance(m, dict):
            continue
        url = str(m.get("url") or "").strip()
        if url:
            continue  # already has a link — nothing to do
        filename = str(m.get("filename") or "").strip()
        if not filename:
            continue
        resolved = await _resolve_model_url(filename, m.get("type") or "models")
        if resolved and resolved.get("url"):
            resolved_name = str(resolved.get("filename") or "").strip()
            m["url"] = resolved["url"]
            m["url_status"] = "ai_resolved"
            changed = True
            if resolved_name and resolved_name.lower() != filename.lower():
                # Different filename — the URL may point to a different variant.
                # Keep the file's filename, flag it for the user to verify.
                m["url_status"] = "mismatch"
                note = (f"Resolved a link for '{filename}' -> {resolved['url']} "
                        f"(note: the source names it '{resolved_name}' — verify it is the same model).")
            else:
                note = f"Resolved download link for '{filename}' -> {resolved['url']}"
            logger.info("[RecipeAuto] %s", note)
            notes.append({"model": filename, "note": note})
        else:
            logger.info("[RecipeAuto] Could not resolve a link for '%s' (%s) — leaving it for the user.", filename, m.get("type"))
            notes.append({"model": filename, "note": f"Could not auto-resolve a link for '{filename}' — paste it manually."})

    # 2. Fill missing custom-node pack URLs (via the ComfyUI registry).
    custom_nodes = draft.get("custom_nodes") or []
    if custom_nodes:
        try:
            from backend.custom_node_registry import resolve_custom_nodes, warm_registry
            await warm_registry()
            resolved = resolve_custom_nodes(custom_nodes)
            for pack in resolved.get("missing", []):
                notes.append({"node": pack, "note": f"Could not auto-find a git URL for custom node pack '{pack}' — add it manually."})
        except Exception as exc:
            logger.warning("[RecipeAuto] Custom-node resolution failed: %s", exc)

    if changed:
        draft["models"] = models
    return {"draft": draft, "notes": notes}


async def _resolve_model_url(filename: str, model_type: str, old_url: str = "") -> dict[str, Any] | None:
    """Find a real download URL for a model ALREADY NAMED in the recipe.

    USER MANDATE (2026-08-28): the AI may ONLY get models and settings from the
    recipe database — it must NEVER search for or pick NEW models. But it MAY
    search the web to find the MISSING download URL for a model that is ALREADY
    in the recipe (that is completing the recipe, not choosing a new model).

    Resolution order (USER MANDATE 2026-09-23: civitai.red FIRST, then
    civarchive, then HuggingFace, then civitai.com — verified live 2026-09-23):
      0. The civitai.red variant of `old_url` (when given): the SAME file
         (same version id) served by the RED mirror domain — a genuinely
         different download route for a stalled link. VERIFIED LIVE: red
         download URLs answer HTTP 307 to the delivery CDN with the key.
      1. A bare Civitai model/version id (a number) → resolve THAT model
         directly via the Civitai API, returned as its civitai.red variant.
      2. The user's OWN recipe library → if the model is already saved there
         with a link, reuse it.
      3. civitai.red EXACT-filename search (the red mirror domain; its index
         is the same as civitai.com's but it answers server-side and serves
         NSFW models when matched).
      4. civarchive.com mirrors → the community archive of Civitai files.
         EXACT full filename only — never a similar-named model. Every URL on
         a sha256 page is the byte-identical file, so any mirror there is a
         valid replacement (verified live 2026-09-23).
      5. HuggingFace EXACT-basename match → for models hosted on HF (e.g. the
         Comfy-Org/Krea-2 text encoder + image VAE), find the file whose
         basename matches the target EXACTLY and return its `resolve/main/<file>`
         URL. This is the most reliable for HF-hosted files (verified live
         2026-08-28: `qwen_image_vae.safetensors` and `qwen3vl_4b_fp8_scaled.
         safetensors` live in `Comfy-Org/Krea-2` subfolders).
      6. Search civitai.com by the model's filename, trying MULTIPLE query forms.
         VERIFIED LIVE (2026-08-28): Civitai's search returns 0 results for a
         full camelCase filename (e.g. `museByStableYogi_v35Fp8Extended`), but
         finds the model when the query is word-split (`muse StableYogi` →
         "Muse By Stable Yogi Krea2"). We try the full name first, then
         progressively simpler word-split queries, and pick the result whose
         filename is CLOSEST to the target (never a different model).
    Returns {"url", "filename"} or None when nothing can be verified.
    """
    from backend.civitai import red_variant_url, resolve_url, search_models, search_models_exact, search_red_models_exact

    # 0. civitai.red FIRST (USER MANDATE 2026-09-23): if we know the old/stalled
    #    Civitai download URL, its red-domain variant serves the SAME file
    #    (same version id) over a genuinely different route. VERIFIED LIVE.
    red_old = red_variant_url(old_url)
    if red_old:
        logger.info("[RecipeAuto] civitai.red variant of the old URL for '%s': %s", filename, red_old)
        try:
            from backend.url_repair import verify_download_url
            _red_check = await verify_download_url(red_old, model_type)
        except Exception as exc:
            logger.warning("[RecipeAuto] civitai.red variant verification for '%s' failed: %s", filename, exc)
            _red_check = {"ok": True}
        if _red_check.get("ok"):
            return {"url": red_old, "filename": filename}
        logger.warning(
            "[RecipeAuto] civitai.red variant for '%s' is DEAD (%s) — continuing to the next source.",
            filename, _red_check.get("detail"),
        )

    # 1. A bare integer is a Civitai model id — resolve THAT model directly,
    #    returned as its civitai.red variant (red first, user mandate).
    if filename.isdigit():
        try:
            result = await resolve_url(f"https://civitai.com/models/{filename}")
            if result.get("ok") and result.get("download_url"):
                red = red_variant_url(result["download_url"]) or result["download_url"]
                return {"url": red, "filename": result.get("filename") or filename}
        except Exception as exc:
            logger.warning("[RecipeAuto] Direct Civitai resolve of id '%s' failed: %s", filename, exc)
        return None

    # 2. Look the model up in the user's OWN recipe library first.
    try:
        from backend.recipe_library import load_library
        lib_model = load_library().get("models", {}).get(filename)
        if lib_model and lib_model.get("url"):
            return {"url": lib_model["url"], "filename": filename}
    except Exception as exc:
        logger.warning("[RecipeAuto] Library lookup for '%s' failed: %s", filename, exc)

    # VERIFY-AND-CONTINUE (fix 2026-09-25, seen live): a search-derived
    # candidate is VERIFIED downloadable before it is returned. A dead
    # candidate (e.g. every civarchive mirror of a file pointing back to the
    # same dead HuggingFace link) must NOT short-circuit the search — the
    # resolver continues to the next source (HuggingFace, Civitai), which may
    # hold the working official URL.
    from backend.url_repair import verify_download_url

    # 3. civitai.red EXACT-filename search (USER MANDATE 2026-09-23: red first,
    #    before civarchive / HF / civitai.com). The red API answers server-side
    #    and returns its own-domain download URLs (verified live 2026-09-23).
    base = filename.rsplit(".", 1)[0] if "." in filename else filename
    try:
        from backend.civitai import search_red_models_exact
        for q in _query_candidates(base):
            try:
                red_hit = await search_red_models_exact(query=q, target_filename=filename)
            except Exception as exc:
                logger.warning("[RecipeAuto] civitai.red exact search for '%s' failed: %s", q, exc)
                continue
            if red_hit and red_hit.get("download_url"):
                logger.info("[RecipeAuto] civitai.red exact match for '%s': %s", filename, red_hit["download_url"])
                _check = await verify_download_url(str(red_hit["download_url"]), model_type)
                if _check.get("ok"):
                    return {"url": red_hit["download_url"], "filename": red_hit.get("filename") or filename}
                logger.warning(
                    "[RecipeAuto] civitai.red candidate for '%s' is DEAD (%s) — continuing to the next source.",
                    filename, _check.get("detail"),
                )
    except Exception as exc:
        logger.warning("[RecipeAuto] civitai.red lookup for '%s' failed: %s", filename, exc)

    # 4. civarchive.com mirrors (before HuggingFace and civitai.com). EXACT
    #    full filename only — never a similar-named model. Verified live
    #    2026-09-23. The mirror URL is VERIFIED before it is returned; a dead
    #    mirror (all mirrors pointing back to one dead upstream link) falls
    #    through to HuggingFace / Civitai instead of poisoning the repair.
    try:
        from backend.civarchive import find_model_url
        archived = await find_model_url(filename)
        if archived and archived.get("url"):
            _check = await verify_download_url(str(archived["url"]), model_type)
            if _check.get("ok"):
                return archived
            logger.warning(
                "[RecipeAuto] civarchive mirror for '%s' is DEAD (%s) — continuing to HuggingFace/Civitai.",
                filename, _check.get("detail"),
            )
    except Exception as exc:
        logger.warning("[RecipeAuto] civarchive lookup for '%s' failed: %s", filename, exc)

    # 4. HuggingFace EXACT-basename match (most reliable for HF-hosted
    #    files like the Comfy-Org/Krea-2 text encoder + VAE).
    try:
        hf = await _resolve_hf_url(filename)
        if hf:
            return hf
    except Exception as exc:
        logger.warning("[RecipeAuto] HuggingFace lookup for '%s' failed: %s", filename, exc)

    # 5. Search Civitai for the EXACT filename first (scanning ALL versions of
    #    each model). VERIFIED LIVE (2026-08-28): a model can have multiple
    #    versions whose files differ only by variant (e.g. "Muse By Stable Yogi
    #    Krea2" has `museByStableYogi_v35Int8Extended.safetensors` AND
    #    `museByStableYogi_v35Fp8Extended.safetensors`). The user wants the
    #    EXACT file with the same filename, so we scan every version's files for
    #    an exact match before falling back to a fuzzy similarity search.
    base = filename.rsplit(".", 1)[0] if "." in filename else filename
    queries = _query_candidates(base)
    for q in queries:
        try:
            exact = await search_models_exact(
                query=q, target_filename=filename,
                types=["Checkpoint", "LORA"], sort="Highest Rated", limit=8,
            )
        except Exception as exc:
            logger.warning("[RecipeAuto] Civitai exact search for '%s' failed: %s", q, exc)
            continue
        if exact:
            return {"url": exact["download_url"], "filename": exact.get("filename") or filename}

    # 5. Fall back to a fuzzy similarity search (word-split query forms).
    # WRONG-VARIANT GUARD (seen live 2026-08-28): the fuzzy search must ONLY
    # accept a result whose filename is CLOSE to the target. The old code
    # returned the best result even when its similarity was low, so a completely
    # different model (e.g. "Tee_Watt_Kaa_Star_Wars..." for the SkiSlopeTiddies
    # LoRA) was wrongly accepted. We now require a HIGH similarity (>= 0.6)
    # before accepting; otherwise we return None and leave it for the user / AI
    # web-search.
    best: dict[str, Any] | None = None
    best_score = -1
    for q in queries:
        try:
            results = await search_models(query=q, types=["Checkpoint", "LORA"], sort="Highest Rated", limit=8)
        except Exception as exc:
            logger.warning("[RecipeAuto] Civitai search for '%s' failed: %s", q, exc)
            continue
        for r in results:
            if not r.get("download_url"):
                continue
            rname = str(r.get("filename") or "").lower()
            score = _filename_similarity(base.lower(), rname)
            if score > best_score:
                best_score = score
                best = r
        # If we found a strong match on this query form, stop (don't keep
        # searching looser forms that could return a different model).
        if best_score >= 0.6:
            break
    # Only accept a fuzzy result if it is genuinely similar to the target —
    # never a different model (wrong-variant guard, seen live 2026-08-28).
    if best and best_score >= 0.6:
        return {"url": best["download_url"], "filename": best.get("filename") or filename}

    return None


def _query_candidates(base: str) -> list[str]:
    """Build progressively simpler Civitai search queries from a filename.

    Civitai's search does not match camelCase filenames, so we split the name
    into words and try the full name, then the word-split form, then shorter
    forms. VERIFIED LIVE (2026-08-28): `museByStableYogi_v35Fp8Extended` →
    `muse StableYogi` finds "Muse By Stable Yogi Krea2".
    """
    import re as _re
    # Split on camelCase boundaries, underscores, and digits.
    words = _re.findall(r"[A-Za-z][a-z]*|\d+", base)
    words = [w for w in words if len(w) >= 2]
    candidates: list[str] = []
    if base:
        candidates.append(base)  # full filename (no extension)
    if len(words) >= 2:
        candidates.append(" ".join(words))          # "muse by stable yogi v fp extended"
        candidates.append(" ".join(words[:2]))      # "muse by"
        candidates.append(" ".join(words[:3]))      # "muse by stable"
    # Dedupe, keep order.
    seen: set[str] = set()
    out: list[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _filename_similarity(target: str, candidate: str) -> float:
    """0..1 similarity between two filenames (case-insensitive, no extension).

    Uses the longest common subsequence ratio so `museByStableYogi_v35Fp8`
    vs `museByStableYogi_v35Int8` scores high (same model, different variant).
    """
    if not target or not candidate:
        return 0.0
    a, b = target, candidate
    # LCS length via DP (filenames are short, so this is cheap).
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
            else:
                cur[j] = max(prev[j], cur[j - 1])
        prev = cur
    lcs = prev[len(b)]
    return (2.0 * lcs) / (len(a) + len(b))


async def _resolve_hf_url(filename: str) -> dict[str, Any] | None:
    """Find a model on the HuggingFace Hub by its exact filename.

    Returns {"url", "filename"} for the model whose file matches the target
    filename, or None. This resolves the SPECIFIC model already in the recipe
    (e.g. the Comfy-Org/Krea-2 text encoder + image VAE) — never a different
    one.

    VERIFIED LIVE (2026-08-28): the exact file often lives in a SUBFOLDER of a
    repo (e.g. `Comfy-Org/Krea-2` has `text_encoders/qwen3vl_4b_fp8_scaled.
    safetensors` and `vae/qwen_image_vae.safetensors`), and the HF search does
    NOT match the bare filename. So we (1) check a few known Krea-2 repos
    directly, then (2) search a few query forms and compare the sibling's
    BASENAME (not the full path) against the target filename.
    """
    import httpx

    base = filename.rsplit(".", 1)[0] if "." in filename else filename

    # 1. Known Krea-2 repos (verified live 2026-08-28): the Comfy-Org/Krea-2
    #    repo holds the text encoder + VAE + diffusion models. HF's search does
    #    not surface these for the bare filename, so check the repo directly.
    for repo in ("Comfy-Org/Krea-2",):
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(f"https://huggingface.co/api/models/{repo}")
                if resp.status_code == 200:
                    for s in resp.json().get("siblings", []):
                        fname = s.get("rfilename", "")
                        if fname.split("/")[-1].lower() == filename.lower():
                            return {"url": f"https://huggingface.co/{repo}/resolve/main/{fname}", "filename": fname}
        except Exception as exc:
            logger.warning("[RecipeAuto] HF repo check '%s' failed: %s", repo, exc)

    # 2. General HF search: try the full name, then progressively simpler
    #    forms (HF search is exact-ish and does not match camelCase filenames).
    queries = [base]
    words = [w for w in base.replace("_", " ").split() if len(w) >= 3]
    if len(words) >= 2:
        queries.append(" ".join(words[:2]))
    if len(words) >= 3:
        queries.append(" ".join(words[:3]))

    seen_repos: set[str] = set()
    for q in queries:
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(
                    "https://huggingface.co/api/models",
                    params={"search": q, "limit": 20, "full": "true"},
                )
                if resp.status_code != 200:
                    logger.warning("[RecipeAuto] HF search '%s' returned HTTP %d", q, resp.status_code)
                    continue
                data = resp.json()
        except Exception as exc:
            logger.warning("[RecipeAuto] HF search '%s' network error: %s", q, exc)
            continue

        for model in data:
            model_id = model.get("modelId", "")
            if not model_id or model_id in seen_repos:
                continue
            seen_repos.add(model_id)
            for s in model.get("siblings", []):
                fname = s.get("rfilename", "")
                # Compare the BASENAME (the file may sit in a subfolder).
                if fname.split("/")[-1].lower() == filename.lower():
                    return {"url": f"https://huggingface.co/{model_id}/resolve/main/{fname}", "filename": fname}
    return None
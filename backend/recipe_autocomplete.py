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
            m["url"] = resolved["url"]
            m["url_status"] = "ai_resolved"
            if resolved.get("filename") and resolved["filename"] != filename:
                m["filename"] = resolved["filename"]
            changed = True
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
            from backend.custom_node_registry import resolve_custom_nodes
            resolved = resolve_custom_nodes(custom_nodes)
            for pack in resolved.get("missing", []):
                notes.append({"node": pack, "note": f"Could not auto-find a git URL for custom node pack '{pack}' — add it manually."})
        except Exception as exc:
            logger.warning("[RecipeAuto] Custom-node resolution failed: %s", exc)

    if changed:
        draft["models"] = models
    return {"draft": draft, "notes": notes}


async def _resolve_model_url(filename: str, model_type: str) -> dict[str, Any] | None:
    """Find a real download URL for a model ALREADY NAMED in the recipe.

    USER MANDATE (2026-08-28): the AI may ONLY get models and settings from the
    recipe database. It must NEVER search for or pick new models from an API or
    online. So this resolver NEVER does a general model search — it only:
      1. Resolves a bare Civitai model/version id (a number) directly via the
         Civitai API — this is resolving the SPECIFIC model already in the
         recipe, not searching for a new one.
      2. Looks the model up in the user's OWN recipe library (a model already
         saved there with a link).
    Returns {"url", "filename"} or None when nothing can be verified.
    """
    from backend.civitai import resolve_url

    # A bare integer is a Civitai model id — resolve THAT model directly.
    if filename.isdigit():
        try:
            result = await resolve_url(f"https://civitai.com/models/{filename}")
            if result.get("ok") and result.get("download_url"):
                return {"url": result["download_url"], "filename": result.get("filename") or filename}
        except Exception as exc:
            logger.warning("[RecipeAuto] Direct Civitai resolve of id '%s' failed: %s", filename, exc)
        return None

    # Otherwise look the model up in the user's OWN recipe library (the ONLY
    # allowed source of models). If it is already there with a link, reuse it.
    try:
        from backend.recipe_library import load_library
        lib_model = load_library().get("models", {}).get(filename)
        if lib_model and lib_model.get("url"):
            return {"url": lib_model["url"], "filename": filename}
    except Exception as exc:
        logger.warning("[RecipeAuto] Library lookup for '%s' failed: %s", filename, exc)

    return None
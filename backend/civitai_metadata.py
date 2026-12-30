"""Civitai-compatible generation metadata for saved images.

CIVITAI METADATA (user decision 2026-11-24): Civitai's own parser reads an
A1111 "parameters" text block plus its "Civitai resources" list of exact
modelVersionIds. A live test proved that a PNG carrying that block publishes
with every Civitai-hosted model attached — its weight, the prompt, the
negative prompt and every setting — with no API parameter supplying them.

This module builds that block from an image's OWN embedded ComfyUI graph and
writes it permanently into the PNG as a "parameters" tEXt chunk. Every model
whose library download link points at Civitai contributes its version id (the
link holds /api/download/models/<id>). A model downloaded from HuggingFace or
a direct link has no Civitai id and is left out of the resource list; its name
still appears in the text "Model:" field.

All log messages are prefixed with [CivitaiMeta] and written in plain English.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx

from backend.civitai import parse_civitai_url
from backend.config import CIVITAI_API_KEY
from backend.image_metadata import (
    _write_png_text_chunk,
    extract_generation_info,
    summarize_graph,
)

logger = logging.getLogger("CivitaiMeta")

# Civitai's resource types are the MODEL types from its own site. Anything the
# library names differently is mapped here; a live lookup corrects it later.
_TYPE_MAP = {
    "checkpoint": "checkpoint",
    "checkpoints": "checkpoint",
    "lora": "lora",
    "loras": "lora",
    "locon": "lora",
    "dora": "lora",
    "embed": "embed",
    "embedding": "embed",
    "embeddings": "embed",
    "textualinversion": "embed",
    "controlnet": "controlnet",
    "vae": "vae",
    "upscaler": "upscaler",
    "upscale_models": "upscaler",
    "diffusion model": "checkpoint",
    "diffusion_models": "checkpoint",
    "text encoder": "checkpoint",
    "text_encoders": "checkpoint",
}

_VERSION_ID_CACHE: dict[str, int | None] = {}
_VERSION_INFO_CACHE: dict[int, dict[str, Any]] = {}


def _library_entry(filename: str) -> dict[str, Any] | None:
    """The shared model-library record for one model file (or None)."""
    try:
        from backend.recipe_library import get_model_entry

        entry = get_model_entry(filename)
        if entry is None:
            # ComfyUI may report a subfolder path ("Krea2\file.safetensors");
            # the library keys on the bare filename.
            entry = get_model_entry(str(filename).replace("\\", "/").rsplit("/", 1)[-1])
        return entry if isinstance(entry, dict) else None
    except Exception as exc:
        logger.warning("[CivitaiMeta] Could not read the model library for '%s': %s", filename, exc)
        return None


def version_id_for(filename: str) -> int | None:
    """The Civitai model VERSION id a model file was downloaded from.

    Read from the model library's download link (any Civitai link form is
    parsed by backend.civitai.parse_civitai_url). Cached per filename — the
    library changes rarely and a generation may save several images at once.
    """
    filename = str(filename or "").strip()
    if not filename:
        return None
    if filename in _VERSION_ID_CACHE:
        return _VERSION_ID_CACHE[filename]
    entry = _library_entry(filename)
    version_id: int | None = None
    if entry:
        for key in ("civitai_version_id", "version_id"):
            try:
                if entry.get(key):
                    version_id = int(entry[key])
                    break
            except (TypeError, ValueError):
                pass
        if version_id is None:
            parsed = parse_civitai_url(str(entry.get("url") or ""))
            if parsed and parsed.get("version_id"):
                version_id = int(parsed["version_id"])
    _VERSION_ID_CACHE[filename] = version_id
    return version_id


def _library_resource_type(filename: str) -> str:
    """Best-effort Civitai resource type before the live lookup corrects it."""
    entry = _library_entry(filename) or {}
    raw = str(entry.get("civitai_type") or entry.get("type") or "").strip().lower()
    return _TYPE_MAP.get(raw, "checkpoint")


def resources_from_summary(summary: dict[str, Any]) -> list[dict[str, Any]]:
    """The "Civitai resources" list for one image's graph summary.

    Every model and LoRA whose library link carries a Civitai version id is
    listed with that exact id; LoRA strengths ride along as their weight.
    Entries without a version id (HuggingFace-only files) are left out — they
    cannot be attached to a Civitai post. Deduped by version id.
    """
    resources: list[dict[str, Any]] = []
    seen: set[int] = set()

    def add(entry: dict[str, Any]) -> None:
        vid = int(entry["modelVersionId"])
        if vid in seen:
            return
        seen.add(vid)
        resources.append(entry)

    for model in summary.get("models") or []:
        name = str(model.get("name") or "").strip()
        vid = version_id_for(name)
        if not vid:
            continue
        add({"type": _library_resource_type(name), "modelVersionId": vid})
    for lora in summary.get("loras") or []:
        name = str(lora.get("name") or "").strip()
        vid = version_id_for(name)
        if not vid:
            continue
        entry: dict[str, Any] = {"type": "lora", "modelVersionId": vid}
        try:
            entry["weight"] = float(lora.get("strength", 1.0))
        except (TypeError, ValueError):
            entry["weight"] = 1.0
        add(entry)
    return resources


async def enrich_resources(resources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill each resource's true Civitai type and names from the live API.

    One GET per unknown version id, cached for the app's lifetime. A failed
    lookup KEEPS the entry as it is — the version id is what Civitai attaches
    by, so an unknown name or type never drops a model. The log shows the
    expected (requested) value beside the found value.
    """
    if not resources or not CIVITAI_API_KEY:
        return resources
    missing = [int(r["modelVersionId"]) for r in resources if int(r["modelVersionId"]) not in _VERSION_INFO_CACHE]
    if missing:
        headers = {"Authorization": f"Bearer {CIVITAI_API_KEY}"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            for vid in missing:
                try:
                    resp = await client.get(f"https://civitai.com/api/v1/model-versions/{vid}", headers=headers)
                    if resp.status_code != 200:
                        logger.info(
                            "[CivitaiMeta] Version %s lookup returned HTTP %s — keeping the library's type '%s'.",
                            vid, resp.status_code, next((r.get("type") for r in resources if r.get("modelVersionId") == vid), "?"),
                        )
                        continue
                    data = resp.json()
                    model = data.get("model") or {}
                    _VERSION_INFO_CACHE[vid] = {
                        "type": _TYPE_MAP.get(str(model.get("type") or "").lower(), str(model.get("type") or "").lower() or "checkpoint"),
                        "modelName": str(model.get("name") or ""),
                        "modelVersionName": str(data.get("name") or ""),
                        "modelId": data.get("modelId"),
                    }
                except Exception as exc:
                    logger.info("[CivitaiMeta] Version %s lookup failed (%s) — keeping the library's type.", vid, exc)
    out: list[dict[str, Any]] = []
    for resource in resources:
        vid = int(resource["modelVersionId"])
        info = _VERSION_INFO_CACHE.get(vid) or {}
        merged = dict(resource)
        if info.get("type"):
            merged["type"] = info["type"]
        if info.get("modelName"):
            merged["modelName"] = info["modelName"]
        if info.get("modelVersionName"):
            merged["modelVersionName"] = info["modelVersionName"]
        merged["modelVersionId"] = vid
        out.append(merged)
    return out


def model_id_for_version(version_id: int) -> int | None:
    """The model id of a version already looked up by enrich_resources (or None)."""
    return (_VERSION_INFO_CACHE.get(int(version_id)) or {}).get("modelId")


def _num(value: Any) -> str:
    """A number the way A1111 writes it (1.0 becomes 1)."""
    if value is None:
        return ""
    try:
        as_float = float(value)
    except (TypeError, ValueError):
        return str(value)
    if as_float == int(as_float):
        return str(int(as_float))
    return f"{as_float:g}"


def build_parameters_text(summary: dict[str, Any], resources: list[dict[str, Any]]) -> str:
    """The A1111 "parameters" block Civitai's parser reads out of the image.

    Prompt first, then the "Negative prompt:" line, then one settings line and
    the "Civitai resources" list. Only values the graph actually carries are
    written — nothing is invented (a made-up hash or seed is worse than none).
    """
    prompt = str(summary.get("positive") or "").strip()
    negative = str(summary.get("negative") or "").strip()
    settings: list[str] = []
    if summary.get("steps") is not None:
        settings.append(f"Steps: {_num(summary.get('steps'))}")
    if summary.get("sampler"):
        settings.append(f"Sampler: {summary.get('sampler')}")
    if summary.get("scheduler"):
        settings.append(f"Schedule type: {summary.get('scheduler')}")
    if summary.get("cfg") is not None:
        settings.append(f"CFG scale: {_num(summary.get('cfg'))}")
    if summary.get("seed") is not None:
        settings.append(f"Seed: {_num(summary.get('seed'))}")
    if summary.get("resolution"):
        # A1111 writes the size as "2048x1152" with a plain lowercase x; the
        # graph summary formats it with spaces and a multiplication sign, and
        # Civitai's parser expects the plain form.
        size = str(summary.get("resolution")).replace("\u00d7", "x").replace("*", "x").replace(" ", "")
        settings.append(f"Size: {size}")
    if summary.get("checkpoint"):
        settings.append(f"Model: {summary.get('checkpoint')}")
    if resources:
        settings.append("Civitai resources: " + json.dumps(resources, ensure_ascii=False, separators=(",", ":")))
    parts = [prompt]
    if negative:
        parts.append("Negative prompt: " + negative)
    if settings:
        parts.append(", ".join(settings))
    return "\n".join(part for part in parts if part)


def embed_parameters(path: Path, resources: list[dict[str, Any]] | None = None) -> bool:
    """Write the Civitai-readable "parameters" chunk into a saved PNG.

    Called right after a generation saves its images, so the file is
    self-describing forever: any upload — the app's button OR the user dragging
    it into Civitai by hand — attaches its models and settings. The existing
    "prompt"/"workflow" chunks are never touched (the app's own recipe viewer
    depends on them). `resources` may be pre-resolved by the publish path to
    carry the live Civitai names and types.
    """
    path = Path(path)
    if path.suffix.lower() != ".png":
        return False
    try:
        info = extract_generation_info(path)
    except Exception as exc:
        logger.warning("[CivitaiMeta] Could not read the embedded graph of %s: %s", path.name, exc)
        return False
    if not info:
        logger.info("[CivitaiMeta] %s has no embedded ComfyUI graph — no Civitai metadata written.", path.name)
        return False
    summary = summarize_graph(info["graph"])
    if not summary.get("positive") and not summary.get("checkpoint"):
        logger.info("[CivitaiMeta] %s has an empty graph summary — no Civitai metadata written.", path.name)
        return False
    if resources is None:
        resources = resources_from_summary(summary)
    text = build_parameters_text(summary, resources)
    ok = _write_png_text_chunk(path, "parameters", text)
    if ok:
        logger.info(
            "[CivitaiMeta] Wrote Civitai metadata into %s — %d model resource(s) with Civitai ids, %d chars.",
            path.name, len(resources), len(text),
        )
    return ok


def title_for(path: Path) -> str:
    """The post title for one image: the AI's own words, else its prompt."""
    from backend.image_metadata import read_post_title_metadata, recipe_for_path

    path = Path(path)
    if path.suffix.lower() in (".mp4", ".webm", ".mov"):
        try:
            import json as _json
            side = path.with_name(path.name + ".json")
            if side.is_file():
                _t = str((_json.loads(side.read_text(encoding="utf-8")) or {}).get("post_title") or "").strip()
                if _t:
                    return _t
        except Exception:
            pass
    title = read_post_title_metadata(path)
    if title:
        return title
    summary = recipe_for_path(path) or {}
    words = str(summary.get("positive") or "").replace("\n", " ").split()
    if not words:
        return ""
    return " ".join(words[:6])[:60]
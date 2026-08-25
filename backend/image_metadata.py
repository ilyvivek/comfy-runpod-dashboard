"""PNG metadata reader — recovers the full generation recipe from saved images.

ComfyUI embeds the complete prompt graph and UI workflow as text chunks
("prompt" and "workflow") inside every PNG it saves. This module parses those
chunks back out (pure Python, no Pillow dependency), so past generations can
be audited: exact prompts, seed, steps, CFG, sampler, and checkpoint names.

Used by the outputs API and the assistant's live snapshot so the AI can see
HOW every recent image was made.

All log messages are prefixed with [ImageMeta] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import struct
import zlib
from pathlib import Path
from typing import Any

logger = logging.getLogger("ImageMeta")

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_png_text_chunks(path: Path) -> dict[str, str]:
    """Extract all tEXt/iTXt chunks from a PNG file. Returns {} for non-PNGs."""
    chunks: dict[str, str] = {}
    try:
        data = path.read_bytes()
    except OSError as exc:
        logger.warning("[ImageMeta] Could not read %s: %s.", path, exc)
        return chunks
    if data[:8] != PNG_SIGNATURE:
        return chunks  # not a PNG (e.g. .webp) — no embedded ComfyUI metadata
    pos = 8
    while pos + 12 <= len(data):
        try:
            length = struct.unpack(">I", data[pos:pos + 4])[0]
            ctype = data[pos + 4:pos + 8]
            body = data[pos + 8:pos + 8 + length]
        except struct.error:
            break
        if ctype == b"tEXt":
            key, _, value = body.partition(b"\x00")
            chunks[key.decode("latin-1", "replace")] = value.decode("latin-1", "replace")
        elif ctype == b"iTXt":
            key, _, rest = body.partition(b"\x00")
            # iTXt layout: compression-flag byte, compression-method byte,
            # language tag \0, translated keyword \0, then the text.
            if len(rest) >= 3:
                compressed = rest[0] == 1
                payload = rest[2:].split(b"\x00", 2)[-1]
                try:
                    if compressed:
                        payload = zlib.decompress(payload)
                    chunks[key.decode("latin-1", "replace")] = payload.decode("utf-8", "replace")
                except Exception:
                    pass
        pos += 12 + length
        if ctype == b"IEND":
            break
    return chunks


def extract_generation_info(path: Path) -> dict[str, Any] | None:
    """Parse the embedded ComfyUI 'prompt' graph out of one PNG.

    Returns {"graph": {...}} when found, None otherwise.
    """
    chunks = _read_png_text_chunks(path)
    raw = chunks.get("prompt")
    if not raw:
        return None
    try:
        graph = json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        logger.warning("[ImageMeta] Embedded 'prompt' chunk in %s was invalid JSON (%s).", path.name, exc)
        return None
    if not isinstance(graph, dict):
        return None
    return {"graph": graph}


def summarize_graph(graph: dict[str, Any]) -> dict[str, Any]:
    """Turn an API-format prompt graph into human-readable generation settings."""
    summary: dict[str, Any] = {
        "positive": None, "negative": None, "seed": None, "steps": None,
        "cfg": None, "sampler": None, "scheduler": None, "checkpoint": None,
    }
    try:
        # Sampler settings: first node carrying a "steps" input wins.
        for node in graph.values():
            inputs = node.get("inputs", {})
            if summary["steps"] is None and "steps" in inputs:
                summary["steps"] = inputs.get("steps")
                summary["cfg"] = inputs.get("cfg")
                summary["sampler"] = inputs.get("sampler_name")
                summary["scheduler"] = inputs.get("scheduler")
                summary["seed"] = inputs.get("seed", inputs.get("noise_seed"))
                pos_ref, neg_ref = inputs.get("positive"), inputs.get("negative")
                if isinstance(pos_ref, list) and str(pos_ref[0]) in graph:
                    summary["positive"] = graph[str(pos_ref[0])].get("inputs", {}).get("text")
                if isinstance(neg_ref, list) and str(neg_ref[0]) in graph:
                    summary["negative"] = graph[str(neg_ref[0])].get("inputs", {}).get("text")
                break
        # Checkpoint name(s): any loader node with a ckpt_name/unet_name input.
        for node in graph.values():
            inputs = node.get("inputs", {})
            name = inputs.get("ckpt_name") or inputs.get("unet_name")
            if name:
                summary["checkpoint"] = name
                break
    except Exception as exc:
        logger.warning("[ImageMeta] Graph summarization hit an unexpected shape (%s) — returning partial summary.", exc)
    return summary


def recent_generations(limit: int = 5) -> list[dict[str, Any]]:
    """Summarize the most recent saved generations (newest first).

    Only PNG files carry embedded ComfyUI metadata; other formats are listed
    with empty summaries.
    """
    from backend.config import OUTPUT_DIR

    results: list[dict[str, Any]] = []
    try:
        png_files = sorted(
            (f for f in OUTPUT_DIR.rglob("*.png") if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
    except Exception as exc:
        logger.warning("[ImageMeta] Could not scan the outputs folder: %s.", exc)
        return results

    for f in png_files[:limit]:
        info = extract_generation_info(f)
        summary = summarize_graph(info["graph"]) if info else {}
        results.append({
            "name": f.name,
            "date": f.parent.name,
            "url": f"/outputs/{f.parent.name}/{f.name}",
            "summary": summary,
        })
    if results:
        logger.info("[ImageMeta] Summarized %d recent generation(s); newest is %s.", len(results), results[0]["name"])
    return results

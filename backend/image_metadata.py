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
import threading
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("ImageMeta")

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_png_text_chunks(path: Path) -> dict[str, str]:
    """Extract all tEXt/iTXt chunks from a PNG file. Returns {} for non-PNGs.

    Reads the whole file with ONE disk read and walks the chunks in memory.
    (The old chunk-by-chunk seeking made ~50 tiny reads per picture, which is
    very slow on a USB drive: ~80 ms per file versus ~19 ms for one read.)
    """
    chunks: dict[str, str] = {}
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        logger.warning("[ImageMeta] Could not read %s: %s.", path, exc)
        return chunks
    if data[:8] != PNG_SIGNATURE:
        return chunks  # not a PNG (e.g. .webp) - no embedded ComfyUI metadata
    pos = 8
    total = len(data)
    while True:
        if pos + 8 > total:
            break
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        pos += 8
        if ctype in (b"tEXt", b"iTXt"):
            body = data[pos:pos + length]
            if len(body) < length:
                break  # truncated file
            pos += length + 4  # body + CRC
            if ctype == b"tEXt":
                key, _, value = body.partition(b"\x00")
                chunks[key.decode("latin-1", "replace")] = value.decode("latin-1", "replace")
            else:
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
        else:
            pos += length + 4  # skip body + CRC
        if ctype == b"IEND":
            break
    return chunks


def _write_png_text_chunk(path: Path, key: str, value: str) -> bool:
    """Insert (or replace) a tEXt chunk with the given key into a PNG file.

    tEXt chunks are plain Latin-1 text; we store the feedback as JSON. The
    chunk is inserted right after the IHDR chunk so it survives re-encoding
    and stays with the image. Returns True on success, False otherwise.
    """
    try:
        data = path.read_bytes()
    except OSError as exc:
        logger.warning("[ImageMeta] Could not read %s to write metadata: %s.", path, exc)
        return False
    if data[:8] != PNG_SIGNATURE:
        logger.warning("[ImageMeta] %s is not a PNG — cannot write feedback metadata.", path)
        return False

    # Build the new tEXt chunk: length(4) + "tEXt"(4) + key\0value + CRC(4).
    try:
        payload = key.encode("latin-1") + b"\x00" + value.encode("latin-1")
    except UnicodeEncodeError:
        # Fall back to iTXt (UTF-8) if the value has non-Latin-1 characters.
        return _write_png_itxt_chunk(path, key, value)
    chunk = struct.pack(">I", len(payload)) + b"tEXt" + payload
    chunk += struct.pack(">I", zlib.crc32(chunk[4:]) & 0xFFFFFFFF)

    # Remove any existing chunk with the same key so we never duplicate.
    out = bytearray(data[:8])  # signature
    pos = 8
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if ctype == b"tEXt":
            k, _, _ = body.partition(b"\x00")
            if k.decode("latin-1", "replace") == key:
                pos += 12 + length
                continue
        out += data[pos:pos + 12 + length]
        pos += 12 + length
        if ctype == b"IEND":
            break

    # Insert the new chunk right after IHDR (the first chunk).
    insert_at = 8 + 8 + struct.unpack(">I", data[8:12])[0] + 4  # after IHDR
    out[insert_at:insert_at] = chunk
    try:
        path.write_bytes(bytes(out))
        logger.info("[ImageMeta] Wrote feedback metadata (%s) into %s.", key, path.name)
        return True
    except OSError as exc:
        logger.warning("[ImageMeta] Could not write %s: %s.", path, exc)
        return False


def _write_png_itxt_chunk(path: Path, key: str, value: str) -> bool:
    """Write an iTXt (UTF-8) chunk — fallback for non-Latin-1 feedback text."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        logger.warning("[ImageMeta] Could not read %s to write iTXt: %s.", path, exc)
        return False
    if data[:8] != PNG_SIGNATURE:
        return False
    # iTXt layout: key \0 compression-flag(0) compression-method(0) lang\0 keyword\0 text
    payload = key.encode("utf-8") + b"\x00\x00\x00\x00\x00" + value.encode("utf-8")
    chunk = struct.pack(">I", len(payload)) + b"iTXt" + payload
    chunk += struct.pack(">I", zlib.crc32(chunk[4:]) & 0xFFFFFFFF)
    out = bytearray(data[:8])
    pos = 8
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if ctype == b"iTXt":
            k, _, _ = body.partition(b"\x00")
            if k.decode("utf-8", "replace") == key:
                pos += 12 + length
                continue
        out += data[pos:pos + 12 + length]
        pos += 12 + length
        if ctype == b"IEND":
            break
    insert_at = 8 + 8 + struct.unpack(">I", data[8:12])[0] + 4
    out[insert_at:insert_at] = chunk
    try:
        path.write_bytes(bytes(out))
        logger.info("[ImageMeta] Wrote feedback metadata (iTXt, %s) into %s.", key, path.name)
        return True
    except OSError as exc:
        logger.warning("[ImageMeta] Could not write %s: %s.", path, exc)
        return False


def write_feedback_metadata(path: Path, feedback: dict[str, Any]) -> bool:
    """Embed the user's feedback (text note) into the PNG itself.

    This keeps the image, its generation recipe, and the user's feedback
    together forever — even if the tracking file is lost or the image is
    copied elsewhere. The feedback is stored as JSON in a 'feedback' tEXt
    chunk. Returns True on success.
    """
    try:
        value = json.dumps(feedback, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        logger.warning("[ImageMeta] Could not serialize feedback for %s: %s.", path, exc)
        return False
    return _write_png_text_chunk(path, "feedback", value)


def write_intent_metadata(path: Path, intent: str) -> bool:
    """Embed an EXPERIMENT TEST INTENT (1-2 sentences) into the PNG itself.

    EXPERIMENT INTENT (user mandate 2026-09-20): when the AI runs an
    experiment batch, each generate step carries an "intent" — what THIS test
    changes and what the user should look for. Writing it into the image's own
    metadata keeps the intent with the image forever, so the Details pane and
    the Rate pane can show it when the user rates the test image. Stored as a
    plain 'intent' tEXt chunk. Returns True on success.
    """
    if not intent or not str(intent).strip():
        return False
    return _write_png_text_chunk(path, "intent", str(intent).strip())


def read_intent_metadata(path: Path, chunks: dict[str, str] | None = None) -> str | None:
    """Read the 'intent' chunk embedded in a PNG (if any). Returns None if absent.

    `chunks` lets a caller that already read the file (a multi-field scan) reuse
    that single read instead of reading the whole PNG again.
    """
    chunks = chunks if chunks is not None else _read_png_text_chunks(path)
    raw = chunks.get("intent")
    return str(raw).strip() if raw and str(raw).strip() else None


def write_post_title_metadata(path: Path, title: str) -> bool:
    """Embed the CIVITAI POST TITLE (a few words) into the PNG itself.

    CIVITAI UPLOAD (user decision 2026-11-24): the dashboard's Upload to
    Civitai button reads this title back and types it into the real Civitai
    post form, so every generated image carries the words the built-in AI
    picked for its post. Stored as a plain 'post_title' tEXt chunk. Returns
    True on success.
    """
    if not title or not str(title).strip():
        return False
    return _write_png_text_chunk(path, "post_title", str(title).strip())


def read_post_title_metadata(path: Path) -> str | None:
    """Read the 'post_title' chunk embedded in a PNG (if any). None if absent."""
    chunks = _read_png_text_chunks(path)
    raw = chunks.get("post_title")
    return str(raw).strip() if raw and str(raw).strip() else None


def write_training_set_metadata(path: Path, group: str) -> bool:
    """Embed a LORA-TRAINING-SET marker into the PNG itself.

    LORA TRAINING GALLERY TAB (user decision 2026-11-26): every image made by
    the generate_training_set action is tagged so the gallery can show it under
    a dedicated "LoRA Training" tab. Stored as a plain 'training_set' tEXt chunk
    holding the set's group id. Returns True on success.
    """
    if not group or not str(group).strip():
        return False
    return _write_png_text_chunk(path, "training_set", str(group).strip())


def read_training_set_metadata(path: Path, chunks: dict[str, str] | None = None) -> str | None:
    """Read the 'training_set' chunk embedded in a PNG (if any). None if absent."""
    chunks = chunks if chunks is not None else _read_png_text_chunks(path)
    raw = chunks.get("training_set")
    return str(raw).strip() if raw and str(raw).strip() else None


def read_feedback_metadata(path: Path) -> dict[str, Any] | None:
    """Read the 'feedback' JSON chunk embedded in a PNG (if any). None if absent.

    The gallery scan called a function of this name that did not exist, so the
    user's saved feedback was silently missing from every gallery entry
    (fixed 2026-11-25, report "Image display issues pt 2").
    """
    return _feedback_from_chunks(_read_png_text_chunks(path))


def _feedback_from_chunks(chunks: dict[str, str]) -> dict[str, Any] | None:
    """Decode the 'feedback' chunk value (a JSON object) from already-read chunks."""
    raw = chunks.get("feedback")
    if not raw or not str(raw).strip():
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_gallery_metadata(path: Path) -> dict[str, Any]:
    """Read the 'feedback' and 'post_title' chunks in ONE file pass.

    The gallery scan reads ~1500 PNGs; reading each file once instead of once
    per field roughly halves that cost. Returns only the keys that exist.
    """
    chunks = _read_png_text_chunks(path)
    out: dict[str, Any] = {}
    fb = _feedback_from_chunks(chunks)
    if fb:
        out["feedback"] = fb
    title = chunks.get("post_title")
    if title and str(title).strip():
        out["post_title"] = str(title).strip()
    tset = chunks.get("training_set")
    if tset and str(tset).strip():
        out["training_set"] = str(tset).strip()
    return out


def write_experiment_metadata(path: Path, data: dict[str, Any]) -> bool:
    """Embed the COMPARISON-EXPERIMENT link (user request 2026-09-24) into the
    PNG itself as a JSON 'experiment' tEXt chunk.

    Fields: group (the comparison group id), role ("baseline"|"variant"|"confirm"),
    variable (the one-line tested variable), image_id (the short user-typable
    ID, e.g. "K7F2"). BLINDING REMOVED (user decision 2026-09-25) — no
    blinded field is written; old images that carry one are ignored by the
    reader. This is IN ADDITION to the per-image 'intent' chunk (unchanged,
    user mandate 2026-09-24). The viewer uses this chunk to offer the
    Experiment view and to show the image ID. Returns True on success.
    """
    if not isinstance(data, dict) or not data:
        return False
    data = {k: v for k, v in data.items() if k != "blinded"}
    try:
        value = json.dumps(data, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        logger.warning("[ImageMeta] Could not serialize experiment metadata for %s: %s.", path, exc)
        return False
    return _write_png_text_chunk(path, "experiment", value)


def read_experiment_metadata(path: Path, chunks: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Read the 'experiment' JSON chunk embedded in a PNG (if any).

    `chunks` lets a multi-field scan reuse one file read (see recent_generations).
    """
    chunks = chunks if chunks is not None else _read_png_text_chunks(path)
    raw = chunks.get("experiment")
    if not raw or not str(raw).strip():
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def extract_generation_info(path: Path, chunks: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Parse the embedded ComfyUI 'prompt' graph out of one PNG.

    Returns {"graph": {...}} when found, None otherwise. `chunks` lets a
    multi-field scan reuse one file read (see recent_generations).
    """
    chunks = chunks if chunks is not None else _read_png_text_chunks(path)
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
    """Turn an API-format prompt graph into human-readable generation settings.

    Extracts EVERY model the graph loads (checkpoint / diffusion model / text
    encoder / vae / each LoRA with its strength), the sampler settings, the
    resolution, and the prompts — so the image viewer can show the COMPLETE
    recipe, not just the first checkpoint (fix 2026-09-20).
    """
    summary: dict[str, Any] = {
        "positive": None, "negative": None, "seed": None, "steps": None,
        "cfg": None, "sampler": None, "scheduler": None, "checkpoint": None,
        "resolution": None, "models": [], "loras": [],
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
        # Resolution: EmptyLatentImage width/height (fix 2026-09-20).
        for node in graph.values():
            inputs = node.get("inputs", {})
            if "width" in inputs and "height" in inputs:
                summary["resolution"] = f"{inputs.get('width')} × {inputs.get('height')}"
                break
        # EVERY model the graph loads, by loader type (fix 2026-09-20): the
        # old code kept only the FIRST checkpoint — the viewer could never show
        # the text encoder, the VAE, or the LoRA stack.
        seen_models: set[str] = set()
        seen_loras: set[str] = set()
        for node in graph.values():
            inputs = node.get("inputs", {})
            ctype = str(node.get("class_type") or "")
            if ctype == "CheckpointLoaderSimple" and inputs.get("ckpt_name"):
                name = str(inputs["ckpt_name"]).replace("\\", "/").rsplit("/", 1)[-1]
                if name not in seen_models:
                    seen_models.add(name)
                    summary["models"].append({"type": "checkpoint", "name": name})
                    if summary["checkpoint"] is None:
                        summary["checkpoint"] = name
            elif ctype == "UNETLoader" and inputs.get("unet_name"):
                name = str(inputs["unet_name"]).replace("\\", "/").rsplit("/", 1)[-1]
                if name not in seen_models:
                    seen_models.add(name)
                    summary["models"].append({"type": "diffusion model", "name": name})
                    if summary["checkpoint"] is None:
                        summary["checkpoint"] = name
            elif ctype == "CLIPLoader" and inputs.get("clip_name"):
                name = str(inputs["clip_name"]).replace("\\", "/").rsplit("/", 1)[-1]
                if name not in seen_models:
                    seen_models.add(name)
                    summary["models"].append({"type": "text encoder", "name": name})
            elif ctype == "VAELoader" and inputs.get("vae_name"):
                name = str(inputs["vae_name"]).replace("\\", "/").rsplit("/", 1)[-1]
                if name not in seen_models:
                    seen_models.add(name)
                    summary["models"].append({"type": "vae", "name": name})
            elif ctype in ("LoraLoader", "LoraLoaderModelOnly") and inputs.get("lora_name"):
                name = str(inputs["lora_name"]).replace("\\", "/").rsplit("/", 1)[-1]
                if name not in seen_loras:
                    seen_loras.add(name)
                    summary["loras"].append({
                        "name": name,
                        "strength": inputs.get("strength", inputs.get("strength_model", 1.0)),
                    })
            # rgthree "Power Lora Loader" stores each LoRA as a NESTED dict
            # {"on": ..., "lora": "Krea2\\<file>.safetensors", "strength": ...}
            # (seen live 2026-08-29 in the recipe graphs).
            for _key, val in inputs.items():
                if isinstance(val, dict) and isinstance(val.get("lora"), str):
                    name = str(val["lora"]).replace("\\", "/").rsplit("/", 1)[-1]
                    if name not in seen_loras:
                        seen_loras.add(name)
                        summary["loras"].append({"name": name, "strength": val.get("strength", 1.0)})
    except Exception as exc:
        logger.warning("[ImageMeta] Graph summarization hit an unexpected shape (%s) — returning partial summary.", exc)
    return summary


def sidecar_path_for(path: Path) -> Path:
    """The recipe sidecar path for a non-PNG output (e.g. a video)."""
    p = Path(path)
    return p.with_name(p.name + ".recipe.json")


def write_output_recipe_sidecar(path: Path, graph: dict[str, Any], params: dict[str, Any] | None = None) -> bool:
    """Write the generation recipe NEXT TO a non-PNG output (e.g. an MP4 video).

    VIDEO METADATA (user request 2026-11-24): a PNG carries its recipe inside
    the file, but an MP4 cannot. The app now saves the same recipe in a small
    sidecar JSON beside every non-PNG output, so the viewer's Details pane shows
    the prompt, models, LoRAs and settings for videos too. PNG outputs are left
    untouched (their metadata is embedded).
    """
    p = Path(path)
    if p.suffix.lower() == ".png":
        return False
    if not isinstance(graph, dict) or not graph:
        logger.warning("[ImageMeta] No graph supplied for %s — no recipe sidecar written.", p.name)
        return False
    try:
        summary = summarize_graph(graph)
        if isinstance(params, dict):
            for key in ("intent", "post_title"):
                if params.get(key):
                    summary[key] = str(params[key])
            for key in ("frames", "fps"):
                if params.get(key) and summary.get(key) is None:
                    summary[key] = params.get(key)
        entry = {
            "summary": summary,
            "graph": graph,
            "generated_at": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
        side = sidecar_path_for(p)
        side.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        logger.info("[ImageMeta] Wrote the generation recipe sidecar for %s (%d KB).", p.name, len(side.read_bytes()) // 1024)
        return True
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("[ImageMeta] Could not write the recipe sidecar for %s: %s", p.name, exc)
        return False


def read_output_recipe_sidecar(path: Path) -> dict[str, Any] | None:
    """Read the sidecar recipe written beside a video/non-PNG output (if any)."""
    side = sidecar_path_for(Path(path))
    if not side.is_file():
        return None
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def recipe_for_path(path: Path) -> dict[str, Any] | None:
    """The generation recipe for ONE saved output, or None if it has none.

    REFERENCE-PICTURE RECIPE (user mandate 2026-11-24): when the user animates or
    feeds a picture the APP generated, the app hands the AI the prompt and the
    settings that made it, so the image/video concept is built from the REAL
    recipe instead of a guess about what the picture shows. A PNG carries the
    ComfyUI 'prompt' graph inside the file; a non-PNG output (a video) carries it
    in the sidecar written when it was saved. A foreign file returns None.
    """
    p = Path(path)
    if p.suffix.lower() == ".png":
        try:
            info = extract_generation_info(p)
        except Exception as exc:
            logger.warning("[ImageMeta] Could not read the embedded recipe from %s: %s.", p, exc)
            return None
        if not info:
            return None
        summary = summarize_graph(info["graph"])
    else:
        side = read_output_recipe_sidecar(p)
        if not side:
            return None
        summary = side.get("summary") if isinstance(side.get("summary"), dict) else None
        if not summary:
            return None
    # Require at least a prompt or a base model, so an empty/foreign graph is
    # treated as "no recipe" rather than a blank block.
    if not any(summary.get(k) for k in ("positive", "checkpoint", "steps")):
        return None
    return summary


# --------------------------------------------------------------------------
# PER-FILE METADATA CACHE (user request 2026-12-13, faster gallery/viewer).
# Reading a PNG's text chunks costs a disk read, and the gallery used to do it
# for every picture on every refresh. The parsed result for each file is now
# kept in memory, keyed by its path and validated against the file's
# modified-time and size, so a picture is read again only when it changed.
# (A small saved copy for restarts is described below.)
# --------------------------------------------------------------------------
_CACHE_LOCK = threading.Lock()
_FILE_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}
_CACHE_COUNTS = {"hits": 0, "saved": 0, "misses": 0}
_CACHE_MAX_ENTRIES = 6000

# SAVED GALLERY CACHE (user request 2026-12-17): the in-memory cache is lost on
# every restart, and re-reading ~550 PNGs from the USB drive took ~36 s. The
# small per-file facts (gallery fields + summary, NOT the big graph) are now also
# saved in data_dir()/gallery_meta_cache.json, keyed by path and validated by the
# file's modified-time (ns) and size. It is a regenerable cache.
_PERSIST_LOCK = threading.RLock()
_PERSIST: dict[str, dict[str, Any]] = {}
_PERSIST_LOADED = False
_PERSIST_DIRTY = False
_PERSIST_LAST_SAVE = 0.0
_PERSIST_MIN_INTERVAL_S = 3.0
_GALLERY_CACHE_FILE_OVERRIDE: Path | None = None  # tests only


def _gallery_cache_file() -> Path:
    if _GALLERY_CACHE_FILE_OVERRIDE is not None:
        return _GALLERY_CACHE_FILE_OVERRIDE
    from backend.data_paths import data_dir
    return data_dir() / "gallery_meta_cache.json"


def _load_persist() -> None:
    """Load the saved cache once (lazily). A missing/corrupt file starts empty."""
    global _PERSIST_LOADED
    with _PERSIST_LOCK:
        if _PERSIST_LOADED:
            return
        _PERSIST_LOADED = True
        f = _gallery_cache_file()
        if not f.is_file():
            logger.info("[ImageMeta] No saved gallery cache at %s yet - starting empty.", f)
            return
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            entries = data.get("entries") if isinstance(data, dict) else None
            if not isinstance(entries, dict):
                raise ValueError("the file has no 'entries' table")
            for k, v in entries.items():
                if isinstance(v, dict) and "mtime_ns" in v and "size" in v and isinstance(v.get("gallery"), dict):
                    _PERSIST[k] = v
            logger.info("[ImageMeta] Loaded %d saved gallery cache entr(ies) from %s.", len(_PERSIST), f.name)
        except Exception as exc:
            logger.warning("[ImageMeta] The saved gallery cache %s is unreadable (%s) - starting empty; it will be rebuilt.", f, exc)
            _PERSIST.clear()


def _persist_put(key: str, stamp: tuple[int, int], parsed: dict[str, Any]) -> None:
    global _PERSIST_DIRTY
    _load_persist()
    with _PERSIST_LOCK:
        _PERSIST[key] = {
            "mtime_ns": stamp[0], "size": stamp[1],
            "gallery": parsed.get("gallery") or {}, "summary": parsed.get("summary") or {},
        }
        _PERSIST_DIRTY = True


def save_gallery_cache_if_dirty(seen_paths: set[str] | None = None, force: bool = False) -> bool:
    """Write the saved cache (atomically) when something changed, at most once per few seconds.

    `seen_paths` (given only by a FULL scan) prunes entries whose file no longer exists.
    Returns True when the file was written.
    """
    global _PERSIST_DIRTY, _PERSIST_LAST_SAVE
    import os
    import time
    _load_persist()
    with _PERSIST_LOCK:
        if seen_paths is not None:
            gone = [k for k in _PERSIST if k not in seen_paths]
            for k in gone:
                _PERSIST.pop(k, None)
            if gone:
                _PERSIST_DIRTY = True
                logger.info("[ImageMeta] Dropped %d saved gallery cache entr(ies) whose picture no longer exists.", len(gone))
        if not _PERSIST_DIRTY:
            return False
        if not force and time.time() - _PERSIST_LAST_SAVE < _PERSIST_MIN_INTERVAL_S:
            return False
        f = _gallery_cache_file()
        tmp = f.with_name(f.name + ".tmp")
        try:
            payload = json.dumps({"version": 1, "entries": _PERSIST}, ensure_ascii=False)
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, f)
            _PERSIST_DIRTY = False
            _PERSIST_LAST_SAVE = time.time()
            logger.info("[ImageMeta] Saved the gallery cache: %d entr(ies), %d KB.", len(_PERSIST), len(payload) // 1024)
            return True
        except Exception as exc:
            logger.warning("[ImageMeta] Could not save the gallery cache %s: %s.", f, exc)
            return False


def _parse_png(path: Path) -> dict[str, Any]:
    """Read one PNG once and derive everything the gallery and details pane need."""
    chunks = _read_png_text_chunks(path)
    info = extract_generation_info(path, chunks)
    summary = summarize_graph(info["graph"]) if info else {}
    graph = info["graph"] if info else None
    nb_raw = chunks.get("nano_banana_meta")
    if nb_raw:
        try:
            nb = json.loads(nb_raw) if isinstance(nb_raw, str) else nb_raw
            if isinstance(nb, dict):
                summary.setdefault("source", nb.get("source") or "nano_banana")
                summary.setdefault("model", nb.get("detected_model") or "Nano Banana")
                if nb.get("prompt"):
                    summary.setdefault("prompt", nb["prompt"])
                if nb.get("user_request"):
                    summary.setdefault("user_request", nb["user_request"])
                for _k in (
                    "width",
                    "height",
                    "file_size",
                    "aspect_ratio",
                    "retry_count",
                    "duration_s",
                    "job_id",
                    "created_at",
                    "backend",
                    "conversation_id",
                    "previous_conversation_id",
                    "plan_index",
                    "batch_id",
                    "post_title",
                    "job_name",
                    "model_mode",
                    "reference_image",
                ):
                    if nb.get(_k) is not None:
                        summary.setdefault(_k, nb[_k])
        except Exception as exc:
            logger.debug("[ImageMeta] Could not parse nano_banana_meta in %s: %s", path.name, exc)
    intent = read_intent_metadata(path, chunks)
    if intent:
        summary["intent"] = intent
    experiment = read_experiment_metadata(path, chunks)
    if experiment:
        experiment = dict(experiment)
        experiment.pop("blinded", None)
        summary["experiment"] = experiment
    gallery: dict[str, Any] = {}
    fb = _feedback_from_chunks(chunks)
    if fb:
        gallery["feedback"] = fb
    title = chunks.get("post_title")
    if title and str(title).strip():
        gallery["post_title"] = str(title).strip()
    tset = chunks.get("training_set")
    if tset and str(tset).strip():
        gallery["training_set"] = str(tset).strip()
    return {"summary": summary, "graph": graph, "gallery": gallery}


def cached_png_info(path: Path) -> dict[str, Any]:
    """The parsed metadata of one PNG, from memory when the file is unchanged.

    Returns {"summary", "graph", "gallery"}. The returned dict is SHARED —
    callers must copy anything they mutate. A fresh parse also updates the saved cache.
    """
    p = Path(path)
    key = str(p)
    try:
        st = p.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {"summary": {}, "graph": None, "gallery": {}}
    with _CACHE_LOCK:
        hit = _FILE_CACHE.get(key)
        if hit and (hit[0], hit[1]) == stamp:
            _CACHE_COUNTS["hits"] += 1
            return hit[2]
    parsed = _parse_png(p)
    with _CACHE_LOCK:
        _CACHE_COUNTS["misses"] += 1
        if len(_FILE_CACHE) >= _CACHE_MAX_ENTRIES:
            for old in list(_FILE_CACHE)[: _CACHE_MAX_ENTRIES // 2]:
                _FILE_CACHE.pop(old, None)
        _FILE_CACHE[key] = (stamp[0], stamp[1], parsed)
    _persist_put(key, stamp, parsed)
    return parsed


def cached_gallery_info(path: Path) -> dict[str, Any]:
    """Just the small 'gallery' dict (feedback / post_title / training_set) of one PNG.

    Order: memory, then the saved cache file (when mtime+size match), then a real
    parse from disk (which fills both caches). Never needs the big graph.
    """
    p = Path(path)
    key = str(p)
    try:
        st = p.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    with _CACHE_LOCK:
        hit = _FILE_CACHE.get(key)
        if hit and (hit[0], hit[1]) == stamp:
            _CACHE_COUNTS["hits"] += 1
            return hit[2].get("gallery") or {}
    _load_persist()
    with _PERSIST_LOCK:
        ent = _PERSIST.get(key)
        if ent and (ent.get("mtime_ns"), ent.get("size")) == stamp:
            with _CACHE_LOCK:
                _CACHE_COUNTS["saved"] += 1
            return ent.get("gallery") or {}
    return cached_png_info(p).get("gallery") or {}


def warm_cache(path: Path) -> None:
    """Parse a freshly saved picture now so its first gallery/viewer use is instant."""
    p = Path(path)
    if p.suffix.lower() == ".png":
        cached_png_info(p)


def forget_cached(path: Path) -> None:
    """Drop one file from the caches (used when a picture is deleted or its metadata edited)."""
    global _PERSIST_DIRTY
    key = str(Path(path))
    with _CACHE_LOCK:
        _FILE_CACHE.pop(key, None)
    _load_persist()
    with _PERSIST_LOCK:
        if _PERSIST.pop(key, None) is not None:
            _PERSIST_DIRTY = True


def take_cache_counts() -> tuple[int, int, int]:
    """Return (from_memory, from_saved_cache, read_from_disk) since the last call and reset them."""
    with _CACHE_LOCK:
        h, s, m = _CACHE_COUNTS["hits"], _CACHE_COUNTS["saved"], _CACHE_COUNTS["misses"]
        _CACHE_COUNTS["hits"] = 0
        _CACHE_COUNTS["saved"] = 0
        _CACHE_COUNTS["misses"] = 0
    return h, s, m


def _video_experiment_map() -> dict[str, dict[str, Any]]:
    """filename -> experiment link, from the experiment history (videos carry no PNG chunk)."""
    out: dict[str, dict[str, Any]] = {}
    try:
        from backend import experiments as _experiments
        for _g in _experiments.load_history().get("groups") or []:
            if not isinstance(_g, dict):
                continue
            for _img in _g.get("images") or []:
                _fn = str(_img.get("filename") or "") if isinstance(_img, dict) else ""
                if _fn:
                    out[_fn] = {
                        "group": str(_g.get("group_id") or ""),
                        "role": str(_img.get("role") or ""),
                        "variable": str(_g.get("variable") or ""),
                        "image_id": str(_img.get("image_id") or ""),
                        "run_id": str(_img.get("run_id") or ""),
                    }
    except Exception as exc:
        logger.warning("[ImageMeta] Could not load the experiment history for video links: %s", exc)
    return out


def details_row(f: Path, include_graph: bool = True, exp_map: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """One details row for one saved output (same shape recent_generations returns)."""
    f = Path(f)
    if f.suffix.lower() == ".png":
        info = cached_png_info(f)
        summary = dict(info["summary"])
        graph = info["graph"]
    else:
        side = read_output_recipe_sidecar(f)
        summary = dict(side.get("summary") or {}) if side else {}
        graph = (side or {}).get("graph") if side else None
        if exp_map is None:
            exp_map = _video_experiment_map()
        experiment = exp_map.get(f.name)
        if experiment:
            experiment = dict(experiment)
            experiment.pop("blinded", None)
            summary["experiment"] = experiment
    entry: dict[str, Any] = {
        "name": f.name,
        "date": f.parent.name,
        "generated_at": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        "url": f"/outputs/{f.parent.name}/{f.name}",
        "summary": summary,
    }
    if include_graph and graph:
        entry["graph"] = graph
    return entry


def recent_generations(limit: int = 5, include_graph: bool = False) -> list[dict[str, Any]]:
    """Summarize the most recent saved generations (newest first).

    Every saved image AND video is listed. A PNG carries its recipe embedded; a
    video carries it in the sidecar written when it was saved. Outputs with no
    recipe (an imported photo) still appear with an empty summary so the viewer
    can say so. include_graph (fix 2026-09-20) attaches the raw workflow graph so
    the viewer can show the full recipe — kept OFF by default so the assistant
    snapshot stays lean.
    """
    from backend.config import OUTPUT_DIR

    results: list[dict[str, Any]] = []
    _EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"}
    try:
        output_files = sorted(
            (f for f in OUTPUT_DIR.rglob("*") if f.is_file() and f.suffix.lower() in _EXTS),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
    except Exception as exc:
        logger.warning("[ImageMeta] Could not scan the outputs folder: %s.", exc)
        return results

    # Videos carry no PNG chunk, so their experiment link comes from the
    # experiment history map, built ONCE per call.
    _exp_by_name = _video_experiment_map()
    for f in output_files[:limit]:
        results.append(details_row(f, include_graph, _exp_by_name))
    if results:
        logger.info("[ImageMeta] Summarized %d recent generation(s); newest is %s.", len(results), results[0]["name"])
    return results

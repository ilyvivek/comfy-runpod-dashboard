"""Reference images — the local store for pictures the user feeds the generator.

USER REQUEST (2026-10-02, Mods_to_make.md line 3): the user wants to feed
pictures into the generator and have it copy aspects of them (a face, a body,
body parts). This module is the LOCAL store for those pictures: they are saved
next to the exe (in the ONE data store) so they persist across sessions and can
be reused, and they are uploaded to the pod's ComfyUI input folder at generation
time (see ComfyClient.upload_image).

All log messages are prefixed [ReferenceImages] and written in plain English.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("ReferenceImages")

REFERENCE_IMAGES_DIRNAME = "reference_images"

# Only real image files may be stored (the pod's LoadImage reads these).
_ALLOWED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _dir() -> Path:
    """The reference-images folder inside the ONE data store."""
    from backend.data_paths import data_dir
    d = data_dir() / REFERENCE_IMAGES_DIRNAME
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[ReferenceImages] Could not create the reference-images folder %s: %s", d, exc)
    return d


def _safe_name(original_name: str) -> str:
    """A filesystem-safe version of the original name (never a path)."""
    base = Path(str(original_name or "image")).name
    base = _SAFE_RE.sub("_", base).strip("._") or "image"
    return base[:120]


def save_reference_image(raw: bytes, original_name: str) -> str:
    """Save an uploaded reference picture; return its stored filename ('' on failure).

    The file is stored as <timestamp>_<safe-original> so same-day uploads can
    never collide. Only real image extensions are accepted.
    """
    if not raw:
        logger.warning("[ReferenceImages] Refused to save an EMPTY reference image (0 bytes).")
        return ""
    safe = _safe_name(original_name)
    ext = Path(safe).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        logger.warning(
            "[ReferenceImages] Refused reference image '%s' — extension '%s' is not an allowed image type %s.",
            safe, ext or "(none)", _ALLOWED_EXTENSIONS,
        )
        return ""
    stored = f"{int(time.time())}_{safe}"
    path = _dir() / stored
    try:
        path.write_bytes(raw)
    except OSError as exc:
        logger.error("[ReferenceImages] Could not write reference image %s: %s", path, exc)
        return ""
    logger.info("[ReferenceImages] Saved reference image '%s' (%d bytes) as '%s'.", original_name, len(raw), stored)
    return stored


def list_reference_images() -> list[dict[str, Any]]:
    """Every stored reference image (newest first)."""
    d = _dir()
    items: list[dict[str, Any]] = []
    try:
        for p in d.iterdir():
            if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
                try:
                    st = p.stat()
                except OSError:
                    continue
                items.append({"filename": p.name, "size": st.st_size, "added_ts": st.st_mtime})
    except OSError as exc:
        logger.warning("[ReferenceImages] Could not list %s: %s", d, exc)
    items.sort(key=lambda x: x.get("added_ts") or 0, reverse=True)
    return items


def reference_image_path(filename: str) -> Path | None:
    """Path to one stored reference image (path-safe; None if missing/unsafe)."""
    name = Path(str(filename or "")).name
    if not name or name != str(filename or ""):
        return None
    p = _dir() / name
    if p.is_file() and p.suffix.lower() in _ALLOWED_EXTENSIONS:
        return p
    return None


def resolve_reference_path(filename: str) -> Path | None:
    """Path to a reference picture from EITHER store (working store first).

    The user can attach a picture from the Saved References library, so its file
    lives in `saved_references/`, not the working `reference_images/` store. The
    generation path must resolve both stores — the vision path already does (see
    main.py `_vision_image_data`). Without this fallback, a saved-reference
    filename named as reference_image / face_reference / control_reference /
    face_identities 400s with "not found in the local store" and the generation
    fails (seen live 2026-11-25: the user attached a saved reference set and all
    3 jobs died on the missing-file check).
    """
    p = reference_image_path(filename)
    if p:
        return p
    try:
        from backend.saved_references import saved_reference_path
        return saved_reference_path(filename)
    except Exception:
        return None


def delete_reference_image(filename: str) -> bool:
    """Delete one stored reference image. Returns True when removed."""
    p = reference_image_path(filename)
    if not p:
        logger.warning("[ReferenceImages] Delete requested for '%s' but it is not a stored reference image.", filename)
        return False
    try:
        p.unlink()
        logger.info("[ReferenceImages] Deleted reference image '%s'.", filename)
        return True
    except OSError as exc:
        logger.error("[ReferenceImages] Could not delete %s: %s", p, exc)
        return False


# ---------------------------------------------------------------- reference sheet
# USER REQUEST (2026-11-24, Mods_to_make.md line 11): several photos of the same
# person are combined into ONE reference sheet — a grid of that person from
# different angles — so the generator receives more than a single view. The sheet
# is stored like any other reference picture, with a small sidecar recording how
# many photos it came from.

_SHEET_NAME_RE = re.compile(r"reference_sheet_(\d+)", re.IGNORECASE)


def _sheet_meta_path(filename: str) -> Path | None:
    p = reference_image_path(filename)
    return p.with_name(p.name + ".sheet.json") if p else None


def compose_reference_sheet(filenames: list[str], max_images: int = 6, cell_px: int = 640) -> str:
    """Combine 2+ stored reference photos into ONE numbered grid sheet.

    Returns the stored sheet filename ("" on failure). Each photo is fitted
    inside one square cell with its aspect ratio preserved, and a number is
    drawn in the corner so the order is unambiguous. The sheet is saved in the
    same reference store (so it can be reused) with a sidecar listing its
    sources. PNG is used so the sheet never loses detail to re-compression.
    """
    import io

    names = [str(n) for n in (filenames or []) if str(n).strip()]
    # De-duplicate while keeping the user's order.
    seen: set[str] = set()
    picked: list[str] = []
    for n in names:
        if n not in seen:
            seen.add(n)
            picked.append(n)
    picked = picked[:max_images]
    if len(picked) < 2:
        logger.warning("[ReferenceImages] A reference sheet needs at least 2 photos; got %d.", len(picked))
        return ""
    paths: list[Path] = []
    for n in picked:
        p = reference_image_path(n)
        if p:
            paths.append(p)
    if len(paths) < 2:
        logger.warning("[ReferenceImages] A reference sheet needs at least 2 READABLE photos; got %d.", len(paths))
        return ""
    try:
        from PIL import Image, ImageDraw, ImageOps
    except Exception as exc:
        logger.error("[ReferenceImages] Pillow is required to build a reference sheet: %s", exc)
        return ""
    n = len(paths)
    cols = 2 if n <= 4 else 3
    rows = (n + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_px, rows * cell_px), (16, 20, 28))
    draw = ImageDraw.Draw(sheet)
    for i, p in enumerate(paths):
        try:
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((cell_px, cell_px))
                col, row = i % cols, i // cols
                x = col * cell_px + (cell_px - im.width) // 2
                y = row * cell_px + (cell_px - im.height) // 2
                sheet.paste(im, (x, y))
        except Exception as exc:
            logger.warning("[ReferenceImages] Could not read '%s' for the sheet: %s", p.name, exc)
            continue
        # Small number badge in the top-left corner of each cell.
        col, row = i % cols, i // cols
        bx, by = col * cell_px + 10, row * cell_px + 10
        draw.rectangle([bx, by, bx + 34, by + 26], fill=(10, 14, 20))
        draw.text((bx + 10, by + 6), str(i + 1), fill=(255, 255, 255))
    buf = io.BytesIO()
    sheet.save(buf, format="PNG")
    stored = save_reference_image(buf.getvalue(), f"reference_sheet_{n}.png")
    if not stored:
        return ""
    meta_path = _sheet_meta_path(stored)
    if meta_path:
        try:
            meta_path.write_text(
                json.dumps({"kind": "sheet", "count": n, "sources": [p.name for p in paths]}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            logger.warning("[ReferenceImages] Could not write the sheet sidecar for %s: %s", stored, exc)
    logger.info(
        "[ReferenceImages] Built reference sheet '%s' from %d photos (%d columns × %d rows) — "
        "the generator now receives several angles of the same person in one picture.",
        stored, n, cols, rows,
    )
    return stored


def reference_sheet_meta(filename: str) -> dict[str, Any] | None:
    """The sidecar of a reference sheet ({"count": N, "sources": [...]}), or None."""
    p = reference_image_path(filename)
    if not p:
        return None
    meta_path = p.with_name(p.name + ".sheet.json")
    if not meta_path.is_file():
        # Older/hand-made sheets still carry the count in the name.
        m = _SHEET_NAME_RE.search(p.name)
        return {"kind": "sheet", "count": int(m.group(1))} if m else None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------- dimensions
# PURE-PYTHON image size readers (no Pillow dependency — the app reads PNG
# chunks by hand elsewhere too). Used by img2img: the canvas MUST match the
# reference picture's shape, or the reference is stretched/cropped and the
# result is distorted (seen live 2026-10-01: a tall portrait on a landscape
# 2048x1152 canvas produced a mangled torso close-up).

def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i, n = 2, len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = int.from_bytes(data[i + 2:i + 4], "big")
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            return (w, h)
        i += 2 + seg_len
    return None


def _bmp_size(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 26 and data[:2] == b"BM":
        w = int.from_bytes(data[18:22], "little", signed=True)
        h = int.from_bytes(data[22:26], "little", signed=True)
        return (abs(w), abs(h))
    return None


def _webp_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    fourcc = data[12:16]
    if fourcc == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return (w, h)
    if fourcc == b"VP8 ":
        w = int.from_bytes(data[26:28], "little") & 0x3FFF
        h = int.from_bytes(data[28:30], "little") & 0x3FFF
        return (w, h)
    if fourcc == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return (w, h)
    return None


def image_dimensions(path: Path) -> tuple[int, int] | None:
    """(width, height) of a stored reference picture, or None if unreadable."""
    try:
        data = Path(path).read_bytes()[:131072]
    except OSError:
        return None
    for fn in (_png_size, _jpeg_size, _bmp_size, _webp_size):
        try:
            r = fn(data)
            if r and r[0] > 0 and r[1] > 0:
                return r
        except Exception:
            continue
    return None


def canvas_for_reference(dims: tuple[int, int], target_mp: float = 2.0) -> tuple[int, int]:
    """A canvas that MATCHES the reference picture's shape (scaled to ~target_mp).

    Each dimension is a multiple of 16 (ComfyUI's requirement) and the canvas is
    at least 2 MP so the img2img result is not stretched. This is what keeps the
    reference's composition intact instead of squashing a tall portrait into a
    wide landscape frame.
    """
    import math
    w, h = int(dims[0]), int(dims[1])
    if w <= 0 or h <= 0:
        return (1024, 1024)
    scale = math.sqrt((target_mp * 1_000_000.0) / float(w * h))
    nw = max(16, int(round(w * scale / 16.0)) * 16)
    nh = max(16, int(round(h * scale / 16.0)) * 16)
    # Rounding to the nearest 16 could land just UNDER the minimum (seen 2026-12-22: 1888x1056 = 1,993,728
    # pixels, refused by the size check). Round the smaller error up until the canvas reaches the minimum.
    while nw * nh < int(target_mp * 1_000_000.0):
        if (nw / float(w)) <= (nh / float(h)):
            nw += 16
        else:
            nh += 16
    return (nw, nh)

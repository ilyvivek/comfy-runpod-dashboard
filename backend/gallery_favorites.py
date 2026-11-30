"""Gallery favorites — the user's starred images (Mods_to_make.md line 27, 2026-09-28).

A simple set of output filenames the user has starred in the gallery. Stored in
ONE JSON file next to the exe (same pattern as stall_history.json). USER-ONLY —
the AI never sees or changes this.
"""
import json
import logging
import shutil
from pathlib import Path
from typing import Any

logger = logging.getLogger("gallery_favorites")

FAVORITES_FILENAME = "gallery_favorites.json"

# FAVES FOLDER MIRROR (user report 2026-11-28, "Copying faves"): a favorited
# image is copied into this folder, and removed from it when the image is
# unfavorited or deleted.
FAVES_DIR = Path(r"C:\Users\Public\Downloads\ComfyUI Faves")


def _path() -> Path:
    """Locate the favorites file in the ONE data store (user mandate 2026-09-25)."""
    from backend.data_paths import data_file
    return data_file(FAVORITES_FILENAME)


def load() -> list[str]:
    """Read the favorites list; return [] if missing/corrupt."""
    path = _path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("favorites", [])
        if not isinstance(data, list):
            return []
        return [str(x) for x in data if str(x).strip()]
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("[GalleryFavorites] Could not read %s (%s) — starting empty.", path, exc)
        return []


def save(names: list[str]) -> None:
    """Write the favorites list to disk (write temp file, then rename)."""
    path = _path()
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"favorites": names}, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        logger.error("[GalleryFavorites] Could not write %s: %s", path, exc)


def toggle(name: str) -> dict[str, Any]:
    """Star or unstar one image (returns the new state + the full list)."""
    name = str(name or "").strip()
    if not name:
        return {"ok": False, "error": "No filename given."}
    names = load()
    if name in names:
        names = [n for n in names if n != name]
        favorited = False
    else:
        names.append(name)
        favorited = True
    save(names)
    logger.info(
        "[GalleryFavorites] %s '%s' (now %d favorite(s)).",
        "Starred" if favorited else "Unstarred", name, len(names),
    )
    return {"ok": True, "favorited": favorited, "favorites": names}


def _faves_dir() -> Path:
    """The faves folder, created if missing (best effort)."""
    try:
        FAVES_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("[GalleryFavorites] Could not create the faves folder %s: %s", FAVES_DIR, exc)
    return FAVES_DIR


def mirror_to_faves(src: Path) -> None:
    """Copy a favorited image into the faves folder (user report 2026-11-28)."""
    src = Path(src)
    try:
        dest = _faves_dir() / src.name
        shutil.copy2(src, dest)
        logger.info("[GalleryFavorites] Copied '%s' into the faves folder.", src.name)
    except OSError as exc:
        logger.warning("[GalleryFavorites] Could not copy '%s' into the faves folder: %s", src, exc)


def remove_from_faves(name: str) -> None:
    """Delete an image from the faves folder (unfavorite or delete)."""
    try:
        dest = FAVES_DIR / str(name)
        if dest.exists():
            dest.unlink()
            logger.info("[GalleryFavorites] Removed '%s' from the faves folder.", name)
    except OSError as exc:
        logger.warning("[GalleryFavorites] Could not remove '%s' from the faves folder: %s", name, exc)


def remove_favorite(name: str) -> None:
    """Remove an image from favorites ENTIRELY — the star list AND the mirror
    folder copy (user report 2026-11-30: when a favorited image is deleted,
    the star must not survive the image)."""
    name = str(name or "").strip()
    if not name:
        return
    names = load()
    if name in names:
        names = [n for n in names if n != name]
        save(names)
        logger.info(
            "[GalleryFavorites] Removed deleted image '%s' from favorites (now %d favorite(s)).",
            name, len(names),
        )
    remove_from_faves(name)

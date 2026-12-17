"""Generates assets/icon.ico — the app's brand icon: a green diamond in a
rounded dark box, matching the in-app logo in the top bar.

Requires Pillow (installed via requirements.txt). Safe to re-run at any time;
scripts/build_exe.bat calls this automatically when the icon is missing.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
SIZE = 256


def build_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded dark background (same style as the in-app brand box)
    d.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=52, fill=(16, 18, 27, 255))
    # Subtle inner border
    d.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=52, outline=(52, 211, 153, 70), width=3)

    cx, cy = SIZE // 2, SIZE // 2

    # Outer diamond (outline) — the ◈ mark
    r_out = 78
    outer = [(cx, cy - r_out), (cx + r_out, cy), (cx, cy + r_out), (cx - r_out, cy)]
    d.polygon(outer, outline=(52, 211, 153, 255), width=10)

    # Inner filled diamond — the ◆ core
    r_in = 34
    inner = [(cx, cy - r_in), (cx + r_in, cy), (cx, cy + r_in), (cx - r_in, cy)]
    d.polygon(inner, fill=(52, 211, 153, 255))

    return img


APP_ICONS_DIR = ASSETS_DIR / "app_icons"
DEFAULT_ICON_ID = "silk"
# The live data folder is dist\ next to this repo root (same place the exe keeps appearance.json).
APPEARANCE_PATH = Path(__file__).resolve().parent.parent / "dist" / "appearance.json"


def chosen_icon_id(appearance_path: Path = APPEARANCE_PATH) -> str:
    """The icon the user picked in the app (appearance.json key app_icon); silk when absent."""
    try:
        val = json.loads(Path(appearance_path).read_text(encoding="utf-8")).get("app_icon")
        if isinstance(val, str) and val:
            return val
    except Exception:
        pass
    return DEFAULT_ICON_ID


def chosen_icon_file(appearance_path: Path = APPEARANCE_PATH, icons_dir: Path = APP_ICONS_DIR) -> Path | None:
    """The chosen .ico (falls back to silk); None when neither exists."""
    for icon_id in (chosen_icon_id(appearance_path), DEFAULT_ICON_ID):
        f = Path(icons_dir) / f"{icon_id}.ico"
        if f.is_file():
            return f
    return None


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    out = ASSETS_DIR / "icon.ico"
    src = chosen_icon_file()
    if src is not None:
        shutil.copyfile(src, out)
        print(f"[OK] Icon {src.name} (the one chosen in the app) copied to {out}")
        return
    print("[WARN] No chosen app icon found - falling back to the old green-diamond icon.")
    img = build_icon()
    img.save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"[OK] Icon written to {out}")


if __name__ == "__main__":
    main()

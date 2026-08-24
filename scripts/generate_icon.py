"""Generates assets/icon.ico — a simple GPU-chip style app icon.

Requires Pillow (installed via requirements.txt). Safe to re-run at any time;
scripts/build_exe.bat calls this automatically when the icon is missing.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
SIZE = 256


def build_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded dark background
    d.rounded_rectangle([8, 8, SIZE - 8, SIZE - 8], radius=48, fill=(16, 18, 27, 255))

    # Green accent bar (evokes "running / zero idle cost")
    d.rounded_rectangle([8, 8, SIZE - 8, 56], radius=24, fill=(34, 197, 94, 255))

    # Chip body
    chip = [56, 88, 200, 196]
    d.rounded_rectangle(chip, radius=20, outline=(148, 163, 184, 255), width=6)
    d.rounded_rectangle([84, 116, 172, 168], radius=10, fill=(59, 130, 246, 255))

    # Chip pins
    for i in range(4):
        x = 76 + i * 32
        d.line([(x, 68), (x, 88)], fill=(148, 163, 184, 255), width=6)   # top pins
        d.line([(x, 196), (x, 216)], fill=(148, 163, 184, 255), width=6)  # bottom pins

    return img


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    img = build_icon()
    out = ASSETS_DIR / "icon.ico"
    img.save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"[OK] Icon written to {out}")


if __name__ == "__main__":
    main()

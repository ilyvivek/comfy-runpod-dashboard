"""Generates assets/icon.ico — the app's brand icon: a green diamond in a
rounded dark box, matching the in-app logo in the top bar.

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


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    img = build_icon()
    out = ASSETS_DIR / "icon.ico"
    img.save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"[OK] Icon written to {out}")


if __name__ == "__main__":
    main()

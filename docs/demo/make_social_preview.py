"""GitHub social preview (the picture a shared repo link shows): 1280 x 640, brand colours only.

    python docs/demo/make_social_preview.py        -> docs/social-preview.png

Navy background, the logo (installer/make_icons.py, the one geometry), the name in white, one sentence,
a pink accent line. GitHub has no API for it: upload it once in the repo's Settings -> General ->
Social preview -> Edit -> Upload an image.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO = Path(__file__).resolve().parents[2]
FONT = REPO / "backend" / "sharkyclips" / "assets" / "fonts" / "ArchivoSC-ExtraBold.ttf"


def main() -> None:
    spec = importlib.util.spec_from_file_location("make_icons", REPO / "installer" / "make_icons.py")
    mi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mi)
    W, H = 1280, 640
    img = Image.new("RGB", (W, H), mi._hex(mi.NAVY))
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse([820, -420, 1700, 380], fill=120)
    img.paste((46, 34, 110), (0, 0), glow.filter(ImageFilter.GaussianBlur(150)))
    glow2 = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow2).ellipse([-420, 240, 420, 900], fill=70)
    img.paste((76, 24, 84), (0, 0), glow2.filter(ImageFilter.GaussianBlur(160)))
    logo = mi.render(184, "dark")
    img.paste(logo, ((W - logo.width) // 2, 84), logo)
    d = ImageDraw.Draw(img)

    def centered(text: str, y: int, size: int, fill) -> None:
        font = ImageFont.truetype(str(FONT), size)
        w = d.textlength(text, font=font)
        d.text(((W - w) / 2, y), text, font=font, fill=fill)

    centered("ClipShift", 292, 92, mi._hex(mi.MARK_INK))
    bar_l, bar_r, bar_y, bar_h = W // 2 - 64, W // 2 + 64, 420, 6
    for x in range(bar_l, bar_r):
        t = (x - bar_l) / (bar_r - bar_l - 1)
        c = mi._mix(mi.MARK_A, mi.MARK_B, t * 2) if t < 0.5 else mi._mix(mi.MARK_B, mi.MARK_C, (t - 0.5) * 2)
        d.line([(x, bar_y), (x, bar_y + bar_h - 1)], fill=c)
    centered("Drop a video, get ready-to-post Shorts.", 448, 40, mi._hex(mi.MARK_INK))
    centered("Free core  ·  local  ·  private", 516, 28, mi._hex("#F9A8D4"))
    out = REPO / "docs" / "social-preview.png"
    img.save(out, optimize=True)
    print(f"written {out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

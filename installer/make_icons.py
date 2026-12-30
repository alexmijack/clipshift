"""Draw the ClipShift logo (a white "CS" monogram on an indigo-to-pink gradient tile) in every
format the app needs.

    python installer/make_icons.py        (needs Pillow: pip install -r backend/requirements-dev.txt)

The mark is one rounded square tile with a diagonal gradient (indigo -> violet -> pink), a soft
top gloss and the "CS" letters cut from Archivo SC ExtraBold (OFL, in backend assets) as plain
vector outlines, so every size and every platform draws exactly the same shape.

Writes assets/icon/clipshift{,-light}.{svg,png}, clipshift-dark-1024.png, clipshift.ico,
clipshift.icns, clipshift-mark.svg (no tile, currentColor), the Windows installer's wizard images
(installer/windows/wizard*.bmp), frontend/public/{favicon.svg,favicon.ico,apple-touch-icon.png,
logo-light.svg,logo-dark.svg,icon-192/512.png,icon-maskable-512.png} and the website's
docs/site/{favicon.svg,favicon.ico,favicon-120.png,apple-touch-icon.png,img/mark.svg,img/logo-*.svg,img/icon-512.png}.
The old sharkyclips.* file names are kept as copies of the same CS mark for old links, never a shark.
The shapes live here once, so all formats match. `--google` also redraws docs/logo-120.png (the
Google OAuth consent screen logo: changing it there asks Google for a new brand review, so it is
never redrawn by default).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "backend" / "sharkyclips" / "assets" / "fonts" / "ArchivoSC-ExtraBold.ttf"

# The ClipShift brand gradient (fixed across themes: it is the logo, not UI chrome).
MARK_A = "#6366F1"   # indigo-500
MARK_B = "#A855F7"   # violet-500
MARK_C = "#EC4899"   # pink-500
MARK_INK = "#FFFFFF"
NAVY = "#0A1020"
TILE_INSET = 2.0
TILE_R = 15.0
EDGE_W = 1.6
# 64 x 64 grid geometry of the "CS" outlines (Archivo SC ExtraBold, cap height 25 px, centred).
CS_C = (
    "M19.76 44.94Q15.71 44.94 12.89 43.53Q10.06 42.13 8.6 39.25Q7.15 36.37 7.15 31.96"
    "Q7.15 25.48 10.41 22.25Q13.67 19.03 19.76 19.03Q23.14 19.03 25.77 20.17Q28.39 21.32 "
    "29.87 23.6Q31.34 25.88 31.34 29.27H24.97Q24.97 27.66 24.33 26.52Q23.69 25.37 22.54 24.75"
    "Q21.4 24.13 19.76 24.13Q17.71 24.13 16.4 24.97Q15.09 25.8 14.47 27.37Q13.85 28.94 13.85 31.16"
    "V32.8Q13.85 35.02 14.47 36.61Q15.09 38.2 16.38 39.02Q17.68 39.84 19.72 39.84Q21.47 39.84 "
    "22.69 39.25Q23.91 38.67 24.55 37.52Q25.19 36.37 25.19 34.77H31.34Q31.34 38.16 29.9 40.42"
    "Q28.47 42.68 25.86 43.81Q23.25 44.94 19.76 44.94Z"
)
CS_S = (
    "M46.03 44.94Q43.66 44.94 41.58 44.52Q39.51 44.1 37.92 43.15Q36.34 42.2 35.43 40.66"
    "Q34.51 39.11 34.51 36.85Q34.51 36.7 34.51 36.52Q34.51 36.34 34.55 36.23H40.86"
    "Q40.86 36.34 40.84 36.5Q40.82 36.66 40.82 36.77Q40.82 37.94 41.42 38.65Q42.02 39.36 "
    "43.12 39.67Q44.21 39.98 45.67 39.98Q46.47 39.98 47.16 39.91Q47.85 39.84 48.4 39.65"
    "Q48.95 39.47 49.37 39.2Q49.78 38.92 49.98 38.54Q50.19 38.16 50.19 37.65Q50.19 36.81 "
    "49.55 36.26Q48.91 35.72 47.83 35.35Q46.76 34.99 45.41 34.66Q44.06 34.33 42.6 33.97"
    "Q41.15 33.6 39.8 33.06Q38.45 32.51 37.38 31.67Q36.3 30.83 35.66 29.58Q35.02 28.32 "
    "35.02 26.53Q35.02 24.57 35.86 23.13Q36.7 21.69 38.18 20.78Q39.65 19.86 41.58 19.45"
    "Q43.52 19.03 45.7 19.03Q47.85 19.03 49.73 19.46Q51.61 19.9 53.06 20.83Q54.52 21.76 "
    "55.34 23.16Q56.16 24.57 56.2 26.53V26.97H49.93V26.72Q49.93 25.88 49.47 25.24Q49.02 24.6 "
    "48.11 24.22Q47.2 23.84 45.85 23.84Q44.5 23.84 43.57 24.09Q42.64 24.35 42.15 24.82"
    "Q41.66 25.29 41.66 25.95Q41.66 26.75 42.3 27.26Q42.93 27.77 44.03 28.14Q45.12 28.5 "
    "46.47 28.81Q47.82 29.12 49.26 29.47Q50.7 29.81 52.04 30.34Q53.39 30.87 54.49 31.69"
    "Q55.58 32.51 56.22 33.71Q56.85 34.92 56.85 36.63Q56.85 39.62 55.45 41.44Q54.05 43.26 "
    "51.59 44.1Q49.13 44.94 46.03 44.94Z"
)
# Font metrics of Archivo SC ExtraBold on a 1000-unit em: used by the raster renderer.
FONT_UPM = 1000.0
FONT_CAP = 686.0
FONT_C_ADV = 752.0
FONT_INK_L = 45.0
FONT_INK_R = FONT_C_ADV + 657.0
CAP_PX = 25.0  # cap height on the 64 grid


def svg(theme: str = "dark", tile: bool = True, size: int | None = None) -> str:
    """theme: dark | light (gradient tile) or mark (no tile, currentColor)."""
    attrs = f' width="{size}" height="{size}"' if size else ""
    p = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"{attrs}>']
    if theme == "mark" or not tile:
        p.append(f'<path d="{CS_C} {CS_S}" fill="currentColor"/>')
        p.append("</svg>")
        return "".join(p) + "\n"
    p.append(
        "<defs>"
        '<linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{MARK_A}"/><stop offset="0.5" stop-color="{MARK_B}"/>'
        f'<stop offset="1" stop-color="{MARK_C}"/></linearGradient>'
        '<linearGradient id="gl" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#fff" stop-opacity="0.26"/>'
        '<stop offset="0.55" stop-color="#fff" stop-opacity="0"/></linearGradient>'
        "</defs>"
    )
    inset = TILE_INSET
    side = 64 - 2 * inset
    p.append(f'<rect x="{inset:g}" y="{inset:g}" width="{side:g}" height="{side:g}" rx="{TILE_R:g}" fill="url(#g)"/>')
    p.append(f'<rect x="{inset:g}" y="{inset:g}" width="{side:g}" height="{side:g}" rx="{TILE_R:g}" fill="url(#gl)"/>')
    p.append(f'<rect x="{inset + 0.5:g}" y="{inset + 0.5:g}" width="{side - 1:g}" height="{side - 1:g}" '
             f'rx="{TILE_R - 0.5:g}" fill="none" stroke="#fff" stroke-opacity="0.18"/>')
    p.append(f'<path d="{CS_C}" fill="{MARK_INK}"/><path d="{CS_S}" fill="{MARK_INK}"/>')
    p.append("</svg>")
    return "".join(p) + "\n"


# ------------------------------------------------------------------ raster


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _mix(a: str, b: str, t: float) -> tuple[int, int, int]:
    ca, cb = _hex(a), _hex(b)
    return tuple(round(x + (y - x) * t) for x, y in zip(ca, cb))  # type: ignore[return-value]


def _gradient_pixels(size: int) -> Image.Image:
    """Diagonal indigo -> violet -> pink gradient on a square."""
    img = Image.new("RGB", (size, size))
    px = img.load()
    a, b, c = _hex(MARK_A), _hex(MARK_B), _hex(MARK_C)
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * (size - 1))
            if t < 0.5:
                k = t * 2
                px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * k) for i in range(3))
            else:
                k = (t - 0.5) * 2
                px[x, y] = tuple(round(b[i] + (c[i] - b[i]) * k) for i in range(3))
    return img


def render(size: int, theme: str = "dark", margin: float = 0.0, tile: bool = True,
           rounded: bool = True, mark_scale: float = 1.0) -> Image.Image:
    """Render the mark at `size` px. margin: transparent border as a share of the size
    (macOS icons sit inside a grid); rounded=False gives a full-bleed square (maskable icon)."""
    big = 1024
    inset = big * margin
    side = big - 2 * inset
    s = side / 64.0

    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    mask = Image.new("L", (big, big), 0)
    md = ImageDraw.Draw(mask)
    if rounded:
        r = (TILE_R if not tile else TILE_R) * s
        md.rounded_rectangle([inset, inset, big - inset - 1, big - inset - 1], radius=r, fill=255)
    else:
        md.rectangle([0, 0, big - 1, big - 1], fill=255)

    grad = _gradient_pixels(big).convert("RGBA")
    img.paste(grad, (0, 0), mask)

    # soft top gloss + thin inner edge, clipped to the tile
    gloss = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    for y in range(big):
        t = y / big
        a = round(66 * max(0.0, 1 - t / 0.55) ** 1.6)
        if a:
            gd.line([(0, y), (big, y)], fill=(255, 255, 255, a))
    gloss.putalpha(Image.composite(gloss.getchannel("A"), Image.new("L", (big, big), 0), mask))
    img.alpha_composite(gloss)
    if rounded:
        edge = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        ed = ImageDraw.Draw(edge)
        ew = max(2, round(EDGE_W * s))
        ed.rounded_rectangle([inset + 1, inset + 1, big - inset - 2, big - inset - 2],
                             radius=(TILE_R - 1) * s, outline=(255, 255, 255, 46), width=ew)
        img.alpha_composite(edge)

    # the CS monogram from the real font, drawn white on its own alpha layer
    mark = Image.new("L", (big, big), 0)
    font_px = CAP_PX * mark_scale * s / (FONT_CAP / FONT_UPM)
    font = ImageFont.truetype(str(FONT), int(round(font_px)))
    k = font_px / FONT_UPM
    ink_w = (FONT_INK_R - FONT_INK_L) * k
    x0 = big / 2 - ink_w / 2 - FONT_INK_L * k
    baseline = big / 2 + ((699.0 - 12.0) / 2.0) * k
    dt = ImageDraw.Draw(mark)
    dt.text((x0, baseline), "C", font=font, fill=255, anchor="ls")
    dt.text((x0 + FONT_C_ADV * k, baseline), "S", font=font, fill=255, anchor="ls")
    img.paste(Image.new("RGBA", (big, big), _hex(MARK_INK) + (255,)), (0, 0), mark)

    if not tile:
        # no tile: keep only the letters, transparent elsewhere
        img.putalpha(mark)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def google_logo(path: Path) -> None:
    """Google OAuth consent screen logo: 120 x 120 PNG, square, under 1 MB. On a solid square
    (no transparent corners: Google crops it itself)."""
    img = Image.new("RGB", (120, 120), _hex(NAVY))
    tile = render(120, "dark")
    img.paste(tile, (0, 0), tile)
    img.save(path, optimize=True)


def pwa_icons(pub: Path) -> None:
    """The phone approval page's app icons (manifest.json): normal + maskable (safe zone)."""
    render(192).save(pub / "icon-192.png")
    render(512).save(pub / "icon-512.png")
    # full-bleed gradient square with the mark inside the 80 % safe zone
    maskable = render(512, rounded=False, mark_scale=0.74).convert("RGB")
    maskable.save(pub / "icon-maskable-512.png")


def wizard_images(dest: Path) -> None:
    """Inno Setup wizard art (BMP, 100 % / 150 % / 200 % sizes): the big side panel is Classic
    navy with the gradient tile and the ClipShift wordmark; the small one is the app icon."""
    font_path = str(FONT)
    for scale, suffix in ((1.0, ""), (1.5, "-150"), (2.0, "-200")):
        w, h = round(164 * scale), round(314 * scale)
        img = Image.new("RGB", (w, h), _hex(NAVY))
        tile_px = round(104 * scale)
        tile = render(tile_px)
        tx, ty = (w - tile_px) // 2, round(78 * scale)
        # soft glow behind the tile
        glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        rr = round(88 * scale)
        cx, cy = w / 2, ty + tile_px / 2
        for k in range(10, 0, -1):
            rad = rr * k / 10
            gd.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(99, 102, 241, 5))
        img.paste(glow, (0, 0), glow)
        img.paste(tile, (tx, ty), tile)
        d = ImageDraw.Draw(img)
        fsize = max(8, round(21 * scale))
        f = ImageFont.truetype(font_path, fsize)
        text = "ClipShift"
        tw = d.textlength(text, font=f)
        d.text(((w - tw) / 2, ty + tile_px + round(26 * scale)), text, font=f, fill=_hex("#FFFFFF"))
        # short accent rule under the name
        rw = round(34 * scale)
        ry = ty + tile_px + round(58 * scale)
        d.rounded_rectangle([(w - rw) / 2, ry, (w + rw) / 2, ry + max(2, round(3 * scale))],
                            radius=max(1, round(1.5 * scale)), fill=_hex(MARK_C))
        img.save(dest / f"wizard{suffix}.bmp")
        sw = round(55 * scale), round(58 * scale)
        small = Image.new("RGB", sw, (255, 255, 255))
        icon = render(min(sw) - round(6 * scale))
        small.paste(icon, ((sw[0] - icon.width) // 2, (sw[1] - icon.height) // 2), icon)
        small.save(dest / f"wizard-small{suffix}.bmp")


def site_icons(site: Path) -> None:
    """The website (docs/site): favicon (svg + ico), apple-touch-icon, header marks."""
    (site / "img").mkdir(parents=True, exist_ok=True)

    def write(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")

    write(site / "favicon.svg", svg("dark"))
    write(site / "img" / "mark.svg", svg("mark", tile=False))
    write(site / "img" / "logo-dark.svg", svg("dark"))
    write(site / "img" / "logo-light.svg", svg("light"))
    render(48).save(site / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)],
                    append_images=[render(16), render(32)], bitmap_format="bmp")
    # Yandex recommends 120 x 120 px; a plain PNG next to the ICO is what its favicon robot accepts best.
    render(120).save(site / "favicon-120.png", optimize=True)
    render(180).save(site / "apple-touch-icon.png", optimize=True)
    render(512).save(site / "img" / "icon-512.png", optimize=True)


def main() -> None:
    import sys

    out = ROOT / "assets" / "icon"
    pub = ROOT / "frontend" / "public"
    out.mkdir(parents=True, exist_ok=True)

    def write(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8", newline="\n")

    for name in ("clipshift.svg", "clipshift-light.svg", "clipshift-dark.svg"):
        write(out / name, svg("dark"))
    write(out / "clipshift-mark.svg", svg("mark", tile=False))
    # old file names kept as copies of the new mark (READMEs and old links never show a shark)
    for name in ("sharkyclips.svg", "sharkyclips-light.svg"):
        write(out / name, svg("light" if "light" in name else "dark"))
    write(out / "sharkyclips-mark.svg", svg("mark", tile=False))
    write(pub / "favicon.svg", svg("dark"))
    write(pub / "logo-light.svg", svg("light"))
    write(pub / "logo-dark.svg", svg("dark"))
    render(512).save(out / "clipshift.png")           # tray + app icon
    render(1024).save(out / "clipshift-light.png")     # main logo (README, light pages)
    render(1024).save(out / "clipshift-dark-1024.png")
    render(180).save(pub / "apple-touch-icon.png")
    pwa_icons(pub)
    ico_sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    render(256).save(out / "clipshift.ico", sizes=[(s, s) for s in ico_sizes],
                     append_images=[render(s) for s in ico_sizes[:-1]])
    render(48).save(pub / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)],
                    append_images=[render(16), render(32)], bitmap_format="bmp")
    render(1024, margin=0.09).save(out / "clipshift.icns")  # macOS: Pillow writes every icns size
    # legacy file names: copies of the same CS mark, so old links and scripts never show a shark
    render(512).save(out / "sharkyclips.png")
    render(1024).save(out / "sharkyclips-light.png")
    render(1024).save(out / "sharkyclips-dark-1024.png")
    render(256).save(out / "sharkyclips.ico", sizes=[(s, s) for s in ico_sizes],
                     append_images=[render(s) for s in ico_sizes[:-1]])
    render(1024, margin=0.09).save(out / "sharkyclips.icns")
    wizard_images(ROOT / "installer" / "windows")
    site_icons(ROOT / "docs" / "site")
    if "--google" in sys.argv:
        google_logo(ROOT / "docs" / "logo-120.png")
    print(f"Icons written to {out}, {pub} and docs/site")


if __name__ == "__main__":
    main()

"""1.2.78 "Vary my style": a batch of clips that doesn't look templated.

With options.vary on, every clip gets its own caption look: style (animation), font and colours
rotate between clips, but stay inside the creator's brand:

  * the brand kit's caption colours (when the brand kit is on) are kept: only the highlight's
    shade moves a little (lighter / darker, same hue), so every clip still reads as "yours";
    without a brand kit the highlight rotates through a small set of colours that work on video
  * the brand kit's caption font, when one is set, stays for every clip; else the bundled display
    fonts rotate (Anton, Bebas Neue, Bangers: OFL, assets/fonts), for Latin-script captions only
    (Russian, Arabic, Chinese, Japanese keep their system font: the bundled ones lack the letters)
  * the order comes from the clip's place in the project (sorted by start time) plus the project
    id, so neighbouring clips always differ and a re-render gives the same look.
"""

from __future__ import annotations

import colorsys
import hashlib
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
# style, font (None = the brand / language default), highlight colour slot
VARIANTS = (
    ("bold", None, 0),
    ("pop", "Anton", 1),
    ("neon", "Bebas Neue", 2),
    ("typewriter", None, 3),
    ("boxed", "Bangers", 1),
    ("karaoke", "Anton", 2),
    ("pop", "Bebas Neue", 0),
    ("neon", None, 3),
)
PALETTE = ("#D9B56A", "#5CE1FF", "#FF5C8A", "#9BFF5C")  # without a brand kit: gold, cyan, pink, lime
NON_LATIN = {"ru", "uk", "bg", "ar", "fa", "he", "zh", "ja", "ko", "el", "hi", "th"}
BUNDLED = {"Anton": "Anton-Regular.ttf", "Bebas Neue": "BebasNeue-Regular.ttf", "Bangers": "Bangers-Regular.ttf"}


def shade(hex_color: str, step: int) -> str:
    """The same hue, a little lighter (step > 0) or darker (step < 0)."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    ll = min(0.85, max(0.35, ll + 0.08 * step))
    r, g, b = colorsys.hls_to_rgb(hh, ll, ss)
    return "#" + "".join(f"{round(v * 255):02X}" for v in (r, g, b))


def _seed(project_id: str) -> int:
    return int(hashlib.sha1(project_id.encode("utf-8")).hexdigest()[:6], 16)


def clip_index(candidates: list[dict], cid: str) -> int:
    order = sorted(candidates, key=lambda c: (float(c.get("start") or 0), str(c.get("id"))))
    return next((i for i, c in enumerate(order) if c.get("id") == cid), 0)


def look(project_id: str, index: int, lang: str | None, brand: dict | None = None) -> dict:
    """The caption options of the clip at `index` (0 = earliest) of a project."""
    n = (index + _seed(project_id)) % len(VARIANTS)
    style, font, slot = VARIANTS[n]
    brand = brand or {}
    out: dict = {"subtitles": style, "look": n}
    if brand.get("caption_font"):
        font = None  # your brand font stays
    if font and (lang or "") not in NON_LATIN:
        out["caption_font"] = font
    if brand.get("caption_highlight"):
        out["caption_highlight"] = shade(str(brand["caption_highlight"]), (0, 1, -1, 2)[slot])
    else:
        out["caption_highlight"] = PALETTE[slot]
    return out


def apply(project, cand: dict, opts):
    """opts with this clip's look (opts.vary on and captions shown), else opts unchanged."""
    if not getattr(opts, "vary", False) or opts.subtitles == "none":
        return opts
    from ..clips import ClipOptions
    from ..web import state

    hl = state.load_highlights(project) or {}
    idx = clip_index(hl.get("candidates") or [cand], str(cand.get("id")))
    lang = None
    try:
        if project.transcript_path.is_file():
            lang = project.load_transcript().get("language")
    except Exception:  # noqa: BLE001
        pass
    brand = None
    if opts.brand:
        try:
            from . import brand as brand_mod

            brand = brand_mod.active()
        except Exception:  # noqa: BLE001
            brand = None
    got = look(project.id, idx, lang, brand)
    got.pop("look", None)
    return ClipOptions.from_dict({**opts.to_dict(), **got})


def copy_fonts(work: Path) -> str:
    """The bundled fonts next to subs.ass; returns the ass filter's fontsdir option."""
    d = work / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    for name in BUNDLED.values():
        src = FONT_DIR / name
        if src.is_file() and not (d / name).is_file():
            (d / name).write_bytes(src.read_bytes())
    return ":fontsdir=fonts"

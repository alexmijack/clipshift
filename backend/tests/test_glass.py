"""1.2.112 glass (frontend/src/ui2.css): every text on the see-through top bar, menus and notes keeps WCAG AA
(4.5:1) whatever lies under them. The worst grounds there are: pure black and pure white right behind the glass
(the blur only ever makes them milder). The real pixels are measured by frontend/scripts/ui2-check.mjs."""

from __future__ import annotations

import re

import pytest
from test_theme_tokens import SRC, colour, ratio, resolve

# glass token -> the colour it is mixed from, the texts that stand on it
ON_GLASS = {
    "glass-bar": ("bg", ["muted", "text", "strong"]),
    "glass-pop": ("surface", ["text", "strong", "muted"]),
}


def _mix(a, b, part):
    return tuple(x * part + y * (1 - part) for x, y in zip(a, b))


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("preset", ["classic", "ocean"])  # High contrast never has glass
def test_every_text_on_glass_is_readable_over_black_and_white(preset, mode):
    t = resolve(preset, mode)
    bad = []
    for token, (base, texts) in ON_GLASS.items():
        part = float(t[token].rstrip("%")) / 100
        assert part < 1, f"{token} is not glass"
        for back in ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)):
            ground = _mix(colour(t, base), back, part)
            for fg in texts:
                if (r := ratio(colour(t, fg), ground)) < 4.5:
                    bad.append(f"{fg} on {token} over {back[0]:.0f}: {r:.2f}")
            if token == "glass-bar":  # the pill of the current place lies on the bar
                pill = colour(t, "gold-soft", ground)
                if (r := ratio(colour(t, "strong"), pill)) < 4.5:
                    bad.append(f"strong on the pill over {back[0]:.0f}: {r:.2f}")
    assert not bad, f"{preset} {mode}: " + ", ".join(bad)


@pytest.mark.parametrize("mode", ["dark", "light"])
@pytest.mark.parametrize("preset", ["classic", "ocean"])
def test_text_stays_readable_on_the_page_glow(preset, mode):
    t = resolve(preset, mode)
    for glow in re.findall(r"rgba\([^)]*\)", t["glass-glow"]):
        ground = _mix(tuple(float(x) / 255 for x in re.findall(r"[\d.]+", glow)[:3]), colour(t, "bg"),
                      float(re.findall(r"[\d.]+", glow)[3]))
        for fg in ("text", "strong", "muted", "gold-text", "link"):
            assert ratio(colour(t, fg), ground) >= 4.5, (preset, mode, fg, glow)


def test_glass_is_off_in_high_contrast_and_for_less_transparency():
    ts = (SRC / "personalize.ts").read_text(encoding="utf-8")
    assert re.search(r'return p\.glass && p\.preset !== "contrast" && .*prefers-reduced-transparency', ts)
    html = (SRC.parent / "index.html").read_text(encoding="utf-8")
    assert "data-glass" in html and "prefers-reduced-transparency" in html  # before the first paint too


def test_the_blur_is_never_on_the_top_bar_itself():
    """A filter on the bar would make it the frame of the fixed panels inside it (they would open in the wrong place)."""
    css = re.sub(r"/\*.*?\*/", "", (SRC / "ui2.css").read_text(encoding="utf-8"), flags=re.S)
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if "backdrop-filter:" in body and ".topbar" in sel:
            assert sel.strip().endswith("::before"), sel.strip()


def test_glass_switch_is_kept_on_the_server():
    from sharkyclips import personal

    base = {"preset": "classic", "mode": "dark"}
    assert personal.clean(base)["glass"] is True  # on by default, also for a look saved before 1.2.112
    assert personal.clean({**base, "glass": False})["glass"] is False

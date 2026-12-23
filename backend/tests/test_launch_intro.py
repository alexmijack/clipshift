"""1.2.88 launch intro: one sequence in three places, every language, light on the GPU, short.

The intro lives in three copies that must stay the same: the launcher's splash page
(backend/sharkyclips/web/splash.html), index.html's last frame (#boot-launch, for the hand-over)
and components/Launch.tsx. Its CSS is the splash block of styles.css (copied into splash.html by
frontend/scripts/sync-splash.mjs).

1. The three copies have the same layers (and the 9 letters of the wordmark).
2. The splash page and index.html know the slogan (and the splash page the skip hint) of every
   UI language, with the same words as the app's locales.
3. index.html uses LF line ends: the browser hashes inline scripts after turning CRLF into LF, the
   server hashes the file's bytes, so a CRLF file breaks the CSP (theme + hand-over scripts blocked).
4. The keyframes animate only transform and opacity (plus the stroke draw of the outline).
5. The sequence fits the 2 s budget, and nothing waits on a fixed timer any more.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sharkyclips import languages

ROOT = Path(__file__).resolve().parents[2]
SPLASH = ROOT / "backend" / "sharkyclips" / "web" / "splash.html"
INDEX = ROOT / "frontend" / "index.html"
DIST_INDEX = ROOT / "frontend" / "dist" / "index.html"
LAUNCH = ROOT / "frontend" / "src" / "components" / "Launch.tsx"
STYLES = ROOT / "frontend" / "src" / "styles.css"
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"

LAYERS = ["launch-stage", "launch-mark-wrap", "launch-glow", "launch-ring", "launch-mark", "launch-l",
          "launch-tile", "launch-mark-a", "launch-mark-b", "launch-mark-c", "launch-gloss-a", "launch-gloss-b",
          "launch-letter-c", "launch-letter-s", "launch-sheen-box", "launch-sheen", "launch-word",
          "launch-word-text", "launch-rule", "launch-slogan"]


def _block() -> str:
    css = STYLES.read_text(encoding="utf-8")
    return css[css.index("/* splash:begin */"):css.index("/* splash:end */")]


def _classes(text: str, attr: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(attr + r'="([^"]+)"', text):
        for c in m.group(1).split():
            if c.startswith("launch-") and c not in ("launch-static",):
                out.append(c)
    return out


def _locale(lang: str, key: str) -> str:
    text = (LOCALES / f"{lang}.ts").read_text(encoding="utf-8")
    m = re.search(r'"' + re.escape(key) + r'":\s*"((?:[^"\\]|\\.)*)"', text)
    assert m, f"{lang}: {key} missing"
    return m.group(1).replace("\\'", "'")


def test_three_copies_have_the_same_layers():
    splash = SPLASH.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    boot = index[index.index('id="boot-launch"'):index.index('<div id="root">')]
    jsx = LAUNCH.read_text(encoding="utf-8")
    stage = jsx[jsx.index("export function LaunchStage"):jsx.index("export default function Launch")]
    for name, seq in (("splash.html", _classes(splash, "class")), ("index.html", _classes(boot, "class")),
                      ("Launch.tsx", _classes(stage, "className"))):
        got = [c for c in seq if c in LAYERS]
        assert got[:len(LAYERS)] == LAYERS or sorted(set(got)) == sorted(LAYERS), f"{name}: {got}"
    # the wordmark is 9 letters (each one moves on its own) in the static copies
    for name, text in (("splash.html", splash), ("index.html", boot)):
        word = re.search(r'class="launch-word-text"[^>]*>(.*?)</span></div>', text, re.S).group(1)
        assert re.sub(r"<[^>]+>", "", word) == "ClipShift" and word.count("<span") == len("ClipShift"), name
    assert '"ClipShift".split("")' in jsx
    # the same logo geometry everywhere (Brand.tsx is the source): the vector "CS" monogram
    brand = (ROOT / "frontend" / "src" / "components" / "Brand.tsx").read_text(encoding="utf-8")

    def _const(name: str) -> str:
        m = re.search(rf"export const {name} =\s*((?:\"[^\"]*\"\s*\+?\s*)+);", brand)
        assert m, name
        return "".join(re.findall(r'"([^"]*)"', m.group(1)))

    cs_c, cs_s = _const("CS_C_PATH"), _const("CS_S_PATH")
    assert cs_c.startswith("M19.76 44.94") and cs_s.startswith("M46.03 44.94")
    for name, text in (("splash.html", splash), ("index.html", boot)):
        assert cs_c in text and cs_s in text, name
        assert "M13 44C17.5" not in text, f"{name} still has the old shark fin"
    assert "FIN_PATH" not in brand and "WAVE_PATH" not in brand


def test_every_ui_language_has_its_slogan_on_the_splash_and_the_boot_frame():
    splash = SPLASH.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    ui = sorted(p.stem for p in LOCALES.glob("*.ts"))
    assert len(ui) == 12 and set(ui) <= set(languages.codes())
    table = splash[splash.index("var T = {"):splash.index("};", splash.index("var T = {"))]
    boot = index[index.index("var S = {"):index.index("};", index.index("var S = {"))]
    for lang in ui:
        row = re.search(r"\b" + lang + r': \["([^"]+)", "[^"]+", .*?, "([^"]+)"\]', table)
        assert row, f"splash.html has no {lang} row"
        assert row.group(1) == _locale(lang, "brand.slogan"), lang
        assert row.group(2) == _locale(lang, "splash.skip"), lang
        assert re.search(r"\b" + lang + r': "' + re.escape(_locale(lang, "brand.slogan")) + '"', boot), \
            f"index.html has no {lang} slogan"


@pytest.mark.parametrize("path", [INDEX, DIST_INDEX, SPLASH], ids=lambda p: p.name + ":" + p.parent.name)
def test_pages_with_inline_scripts_use_lf_line_ends(path):
    assert b"\r" not in path.read_bytes(), f"{path} has CRLF line ends (CSP script hashes would not match)"


def test_keyframes_animate_only_transform_and_opacity():
    allowed = {"transform", "opacity", "stroke-dashoffset"}  # the outline's draw (112 px, short)
    block = _block()
    frames = re.findall(r"@keyframes\s+(l-[\w-]+)\s*\{(.*?)\}\s*\}", block, re.S)
    assert len(frames) >= 10
    for name, body in frames:
        props = set(re.findall(r"([a-z-]+)\s*:", body))
        assert props <= allowed, f"{name} animates {props - allowed}"
    # no layout / paint-heavy properties in the transitions either
    assert not re.search(r"transition[^;]*\b(width|height|left|top|letter-spacing|clip-path|filter)\b", block)


def _seconds(v: str) -> float:
    return float(v[:-2]) / 1000 if v.endswith("ms") else float(v[:-1])


def test_the_sequence_fits_two_seconds_and_never_waits_on_a_fixed_timer():
    block = _block()
    jsx = LAUNCH.read_text(encoding="utf-8")
    seq = int(re.search(r"SEQ_MS = (\d+)", jsx).group(1))
    fly = int(re.search(r"FLY_MS = (\d+)", jsx).group(1))
    assert seq + fly <= 2000
    ends = []
    for rule in re.findall(r"animation:\s*([^;]+);", block):
        if "infinite" in rule:
            continue  # the breath while start-up takes longer
        for part in rule.split(","):
            times = re.findall(r"\d*\.?\d+m?s\b", part)
            if times:
                ends.append(sum(_seconds(t) for t in times[:2]))
    # everything that tells the story is done when the hand-over starts (the slogan may finish
    # its last few pixels during the flight, where it fades anyway)
    assert max(ends) * 1000 <= seq + 100, max(ends)
    splash = SPLASH.read_text(encoding="utf-8")
    assert "var SEQ = MOTION" in splash and "HURRY" in splash
    assert "var MIN" not in splash  # 1.2.87 waited 1.8 s even when the server was up
    assert "INTRO_MS" not in jsx

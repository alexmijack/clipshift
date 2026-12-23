"""Phase 5 (README in 12 languages): every README links all languages, points at the current VERSION
(badge + the installer download), shows the same media, and has no broken local link or anchor."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[2]
LANGS = ["tr", "es", "pt", "de", "fr", "hu", "pl", "ru", "ar", "zh", "ja"]
FILES = ["README.md"] + [f"README.{lang}.md" for lang in LANGS]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _slug(heading: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped (letters of every script kept), spaces -> '-'."""
    text = re.sub(r"<[^>]+>|[*_`]", "", heading).strip().lower()
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in " -":
            out.append("-" if ch == " " else ch)
        elif cat[0] in "LNM" or ch == "_":
            out.append(ch)
    return "".join(out)


def _links(text: str) -> list[str]:
    md = re.findall(r"\]\(([^)\s]+)\)", text)
    html = re.findall(r'(?:href|src|srcset)="([^"]+)"', text)
    return md + html


@pytest.mark.parametrize("name", FILES)
def test_readme_links_every_language(name):
    head = _read(name)[:1500]
    for other in FILES:
        if other != name:
            assert f'href="{other}"' in head, f"{name} does not link {other} at the top"


@pytest.mark.parametrize("name", FILES)
def test_readme_points_at_current_version(name):
    text = _read(name)
    assert f"-{VERSION}-0E1A33" in text, f"{name}: the version badge is not {VERSION}"
    url = f"https://github.com/utkualsir/sharkyclips/releases/download/v{VERSION}/ClipShift-Setup-{VERSION}.exe"
    assert url in text, f"{name}: the download button does not point at the {VERSION} installer"
    old = set(re.findall(r"ClipShift-Setup-(\d+\.\d+\.\d+)\.exe", text)) - {VERSION}
    assert not old, f"{name} still names an old installer: {old}"


@pytest.mark.parametrize("name", FILES)
def test_readme_local_links_and_anchors_resolve(name):
    text = _read(name)
    anchors = {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", text, flags=re.M)}
    for link in _links(text):
        if link.startswith(("http://", "https://", "mailto:")):
            continue
        path, _, frag = link.partition("#")
        if not path:
            assert unquote(frag) in anchors, f"{name}: #{frag} is no heading (have {sorted(anchors)})"
            continue
        target = ROOT / unquote(path)
        assert target.exists(), f"{name}: {path} does not exist"
        if frag and target.suffix == ".md":
            heads = {_slug(h) for h in re.findall(r"^#{1,6} (.+)$", target.read_text(encoding="utf-8"), flags=re.M)}
            assert frag in heads, f"{name}: {path}#{frag} is no heading there"


def test_readmes_show_the_same_media_and_sections():
    def media(text: str) -> list[str]:
        return sorted(x for x in _links(text) if re.search(r"\.(png|gif|webp|svg)$", x))

    want = media(_read("README.md"))
    assert "docs/readme/demo.gif" in want
    n_sections = len(re.findall(r"^#{2,3} ", _read("README.md"), flags=re.M))
    for name in FILES[1:]:
        text = _read(name)
        assert media(text) == want, f"{name} shows other images than README.md"
        assert len(re.findall(r"^#{2,3} ", text, flags=re.M)) == n_sections, f"{name} has other sections than README.md"


def test_readme_media_stays_small():
    """The page must load fast: the GIF under 4 MB, every screenshot under 400 KB."""
    for f in (ROOT / "docs" / "readme").iterdir():
        limit = 4_000_000 if f.suffix == ".gif" else 400_000
        assert f.stat().st_size < limit, f"{f.name} is {f.stat().st_size // 1024} KB"

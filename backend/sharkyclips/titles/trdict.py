"""1.2.84: an offline Turkish spelling dictionary for titles and descriptions.

The data is hunspell-tr (https://github.com/tdd-ai/hunspell-tr, commit 7302eca, MPL-2.0, licence
next to the file), shipped unchanged as `dict/tr_TR.zip` (LZMA, ~5 MB; 36 MB unpacked).

Why not a hunspell engine: spylls needs ~770 MB of RAM for this dictionary. The tr_TR.aff of
hunspell-tr is "flat": every suffix flag is ONE rule that appends a whole suffix string (no strip,
no condition, no compounds), so a word is known when it is a listed stem, or a listed stem + one
suffix that the stem's flags allow. This reader keeps the stems with their raw flag bytes (~60 MB)
and parses one stem's flags only when a word needs it.

Words with an apostrophe count by the part before it ("Viktor'la" -> "Viktor", a name that the
caller allows). wordfreq (lexicon.py) stays the fallback when the file is missing.
"""

from __future__ import annotations

import functools
import io
import re
import threading
import zipfile
from pathlib import Path

DICT_FILE = Path(__file__).resolve().parent / "dict" / "tr_TR.zip"
_lock = threading.Lock()


def available() -> bool:
    return DICT_FILE.is_file()


def tr_lower(text: str) -> str:
    return text.replace("I", "ı").replace("İ", "i").lower()


@functools.lru_cache(maxsize=1)
def _load() -> tuple[dict[str, bytes], dict[str, list[int]]] | None:
    """(stem -> raw flag bytes, suffix -> flag ids). None when the dictionary is missing / broken."""
    if not available():
        return None
    with _lock:
        try:
            with zipfile.ZipFile(DICT_FILE) as z:
                aff = z.read("tr_TR.aff").decode("utf-8")
                dic = z.read("tr_TR.dic")
        except (OSError, zipfile.BadZipFile, KeyError):
            return None
    suffixes: dict[str, list[int]] = {}
    for line in aff.splitlines():
        if not line.startswith("SFX "):
            continue
        p = line.split()
        # "SFX <flag> <strip> <suffix> <cond>" (the header line "SFX <flag> N 1" has 4 fields)
        if len(p) >= 5 and p[2] == "0":
            suffixes.setdefault(p[3].split("/")[0], []).append(int(p[1]))
    stems: dict[str, bytes] = {}
    for raw in io.BytesIO(dic).read().split(b"\n")[1:]:  # first line: the stem count
        raw = raw.strip()
        if not raw:
            continue
        stem, _, flags = raw.partition(b"/")
        key = tr_lower(stem.decode("utf-8", "replace"))
        stems[key] = (stems[key] + b"," + flags) if key in stems and flags else (flags or stems.get(key, b""))
    return stems, suffixes


@functools.lru_cache(maxsize=4096)
def _flags(stem: str) -> frozenset[int]:
    data = _load()
    raw = data[0].get(stem, b"") if data else b""
    return frozenset(int(x) for x in raw.split(b",") if x.isdigit())


@functools.lru_cache(maxsize=100_000)
def known(word: str) -> bool:
    """`word` (any case) is a Turkish word form in hunspell-tr. True when the dictionary is missing
    (the caller falls back to wordfreq)."""
    data = _load()
    if data is None:
        return True
    stems, suffixes = data
    w = tr_lower(word.strip())
    if not w:
        return True
    if w in stems:
        return True
    for i in range(1, len(w)):
        ids = suffixes.get(w[i:])
        if ids and w[:i] in stems:
            fl = _flags(w[:i])
            if any(f in fl for f in ids):
                return True
    return False


def is_suffix(text: str) -> bool:
    """`text` is a whole suffix string of the dictionary ("yi", "ları", "dan"): for game terms + suffix."""
    data = _load()
    return bool(data and tr_lower(text) in data[1])


WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)


def words(text: str) -> list[str]:
    """The words of a text, an apostrophe suffix cut off ("PENTA'YI" -> "PENTA"); "*" words skipped."""
    out = []
    for m in WORD_RE.finditer(text or ""):
        w = re.split(r"['’]", m.group(0))[0]
        end = m.end()
        if end < len(text) and text[end] == "*" or (m.start() > 0 and text[m.start() - 1] == "*"):
            continue  # a censored word ("S*KTİR"): checked elsewhere
        if w:
            out.append(w)
    return out

"""Caption vocabulary (1.2.78): the words captions must get right, per game and per language.

Competitors' captions fail most on non-English streams: champion / agent / weapon / map names,
streamer names and slang. One vocabulary feeds two places:

  1. Whisper hints: `hint_text()` goes to faster-whisper as `hotwords` (mlx: initial prompt), so
     the decoder prefers "Reyna" over "rayna" while it transcribes. Only your words and the game's
     names, yours first (the prompt is ~220 tokens); slang is never a hint (it made Whisper hear
     "EZ" in a spoken "okay"), it is only used to fix spellings.
  2. Auto-correction after transcription (`Vocab.correct_word`, used by edit/proof.fix_words, so
     the preview, the render and the Easy caption sheet all agree):
       - fixed misspellings: built-in per language (assets/vocab/<lang>.json "fix", Turkish first:
         "hedşot" -> "headshot") + the words you retyped once (config caption_corrections)
       - fuzzy: a word that is not a normal word of the language and is very close to a vocabulary
         name is spelled like the name ("Reina" -> "Reyna"). Turkish suffixes are kept and a proper
         name gets the apostrophe Turkish spelling wants: "reynayı" -> "Reyna'yı".

Where the words come from (merged, first wins):
  config "caption_vocab": {"all": [...], "<game id>": [...]}   your own words (Settings > Caption words;
                           a one-tap fix of an unknown word lands in the project's game list)
  config "glossary"        your title glossary (names you want spelled right everywhere)
  game profile             names: terms (game/profiles/<id>/profile.json), games.json terms, League of
                           Legends champion names (when the icons were downloaded); phrases: vocabulary[lang]
  assets/vocab/<lang>.json built-in slang / gaming words
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from . import config

ASSETS = Path(__file__).resolve().parent / "assets" / "vocab"
HINT_CHARS = 600  # ~200 Whisper tokens: faster-whisper keeps half of the 448-token context for the prompt
MAX_TERMS = 400
# Turkish case / possessive / plural endings a name can carry ("Reyna'yı", "Vandal'la", "Jett'in")
TR_SUFFIXES = sorted({
    "ı", "i", "u", "ü", "yı", "yi", "yu", "yü", "a", "e", "ya", "ye", "da", "de", "ta", "te", "dan", "den",
    "tan", "ten", "la", "le", "yla", "yle", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "ları", "leri",
    "lar", "ler", "ların", "lerin", "lara", "lere", "sı", "si", "su", "sü", "ım", "im", "um", "üm",
    "dır", "dir", "tır", "tir", "ydı", "ydi", "cı", "ci", "cu", "cü",
}, key=len, reverse=True)
_EDGE = re.compile(r"^[\W_]+|[\W_]+$")


def _upper(text: str, lang: str | None) -> str:
    if lang == "tr" and not text.isascii():
        return text.replace("i", "İ").replace("ı", "I").upper()
    if lang == "tr":
        return "".join("İ" if ch == "i" else ch.upper() for ch in text)
    return text.upper()


@functools.lru_cache(maxsize=1)
def _english_game_words() -> frozenset[str]:
    try:
        from .titles.style import ascii_words

        return frozenset(ascii_words()) | {"kill", "ace", "clutch", "headshot", "revive", "spawn", "carry"}
    except Exception:  # noqa: BLE001
        return frozenset({"kill", "ace", "clutch", "headshot", "revive", "spawn", "carry"})


def _fold(text: str, lang: str | None) -> str:
    from .edit.words import fold

    return fold(text, lang)


def _zipf(word: str, lang: str | None) -> float:
    try:
        from .titles import lexicon

        return lexicon.zipf(lexicon.lower(word, lang), lang or "en")
    except Exception:  # noqa: BLE001
        return 0.0


def _common(word: str, lang: str | None) -> bool:
    """A normal word of the language (never "corrected" into a game name)."""
    return _zipf(word, lang) >= 2.5


_SOUNDS = (("ph", "f"), ("th", "t"), ("ck", "k"), ("sh", "s"), ("ch", "c"), ("ee", "i"), ("oo", "u"),
           ("q", "k"), ("w", "v"), ("x", "ks"), ("j", "c"), ("y", "i"), ("ı", "i"))


def _one_off(a: str, b: str) -> bool:
    """At most one letter different (changed, added or missing), both at least 3 letters."""
    if min(len(a), len(b)) < 3 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def sound_key(folded: str) -> str:
    """How a name sounds to a Turkish ear, roughly: "phantom" ~ "fantom", "reyna" ~ "reina", "jett" ~ "cet"."""
    k = folded
    for a, b in _SOUNDS:
        k = k.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^\w]", "", k))


@functools.lru_cache(maxsize=16)
def builtin(lang: str) -> dict:
    p = ASSETS / f"{lang}.json"
    if not p.is_file():
        return {"terms": [], "fix": {}}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {"terms": [str(t) for t in data.get("terms") or []],
            "fix": {str(k).lower(): str(v) for k, v in (data.get("fix") or {}).items() if " " not in str(k)}}


def user_lists() -> dict[str, list[str]]:
    raw = config.get("caption_vocab") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if isinstance(v, list):
            clean = clean_terms(v)
            if clean:
                out[str(k)] = clean
    return out


def clean_terms(items) -> list[str]:
    out: list[str] = []
    for t in items if isinstance(items, list) else []:
        t = " ".join(str(t).split())[:60]
        if t and t not in out and not t.startswith(("-", "#")):
            out.append(t)
    return out[:MAX_TERMS]


def game_terms(game: str | None, lang: str | None) -> list[str]:
    """Built-in names of one game: the profile's terms + words for this language, games.json, champions."""
    if not game:
        return []
    from .game import gameprofiles

    prof = gameprofiles.get(game) or {}
    out = list(prof.get("terms") or [])
    try:
        from .titles import glossary

        name = prof.get("name")
        out += list((glossary._games().get(name or "") or {}).get("terms") or [])
    except Exception:  # noqa: BLE001
        pass
    if game == "lol":
        out += _champions()
    return clean_terms(list(dict.fromkeys(out)))[:MAX_TERMS]


def game_phrases(game: str | None, lang: str | None) -> list[str]:
    """What streamers of this game say (profile "vocabulary": "tek mermi", "ohaa"): hints, never fuzzy targets."""
    if not game:
        return []
    from .game import gameprofiles

    voc = (gameprofiles.get(game) or {}).get("vocabulary") or {}
    if not isinstance(voc, dict):
        return []
    return clean_terms(list(voc.get("all") or []) + list(voc.get(lang or "") or []))


def _champions() -> list[str]:
    try:
        from .game import champions

        f = champions.icon_dir() / "champions.json"
        if f.is_file():
            data = json.loads(f.read_text(encoding="utf-8"))
            names = (data.get("names") or {}).values() if isinstance(data, dict) else []
            return [str(n) for n in names if isinstance(n, str)]
    except Exception:  # noqa: BLE001
        pass
    return []


@dataclass
class Vocab:
    game: str | None
    lang: str | None
    mine: list[str] = field(default_factory=list)      # your words (this game + all games + glossary)
    names: list[str] = field(default_factory=list)     # the game's built-in names
    slang: list[str] = field(default_factory=list)     # built-in words of the language
    fixes: dict[str, str] = field(default_factory=dict)  # folded wrong word -> right spelling

    @property
    def terms(self) -> list[str]:
        return list(dict.fromkeys(self.mine + self.names + self.slang))

    def hint_text(self, limit: int = HINT_CHARS) -> str:
        """Comma-separated words for Whisper: yours, then the game's names. Never the slang: a short
        hint like "EZ" made Whisper write "EZ" for a spoken "okay" (measured on the sample, 1.2.78)."""
        out, n = [], 0
        for t in dict.fromkeys(self.mine + self.names):
            if n + len(t) + 2 > limit:
                break
            out.append(t)
            n += len(t) + 2
        return ", ".join(out)

    # ------------------------------------------------------------------ correction

    @functools.cached_property
    def _single(self) -> dict[str, str]:
        """folded term -> canonical (single words)."""
        out: dict[str, str] = {}
        for t in self.terms:
            if " " not in t and len(t) >= 2:
                out.setdefault(_fold(t, self.lang), t)
        return out

    @functools.cached_property
    def _keys(self) -> dict[str, list[tuple[str, str]]]:
        """sound key -> [(key, canonical)] of the names (fuzzy only towards names, never towards slang)."""
        b: dict[str, list[tuple[str, str]]] = {}
        for f, t in self._single.items():
            if len(f) >= 4 and t not in self.slang:
                k = sound_key(f)
                b.setdefault(k[:1], []).append((k, t))
        return b

    def _near(self, core: str) -> str | None:
        """The vocabulary word this one is (exact, sounds the same, or one letter off), else None."""
        f = _fold(core, self.lang)
        if not f:
            return None
        exact = self._single.get(f)
        if exact:
            return exact
        if len(f) < 4:
            return None
        k = sound_key(f)
        cands = self._keys.get(k[:1], [])
        z = _zipf(core, self.lang)
        same = [t for tk, t in cands if tk == k]
        if same:  # "reina" sounds like "Reyna": fine unless it is a really common word
            return same[0] if z < 4.0 else None
        if z >= 2.5:  # a normal word ("soba") is never bent into a name ("Sova")
            return None
        best, score = None, 0.0
        for tk, term in cands:
            if abs(len(tk) - len(k)) > 1:
                continue
            r = SequenceMatcher(None, k, tk).ratio()
            need = 0.8 if len(tk) >= 6 else 0.75
            if r >= need and r > score and (len(tk) >= 6 or k[-1] == tk[-1]):
                best, score = term, r
        return best

    def correct_word(self, word: str) -> str:
        """The word spelled the vocabulary's way (punctuation around it kept), or unchanged."""
        m = re.match(r"^([\W_]*)(.*?)([\W_]*)$", word, re.S)
        lead, core, tail = m.groups() if m else ("", word, "")
        if not core:
            return word
        # Turkish apostrophe already written: "Reina'yı" -> stem "Reina", suffix "yı"
        stem, apos, suf = core, "", ""
        if "'" in core or "’" in core:
            stem, apos, suf = re.split(r"(['’])", core, maxsplit=1)
        end = apos + suf
        letters = [ch for ch in stem if ch.isalpha()]
        caps = len(letters) >= 2 and all(ch.isupper() for ch in letters)

        def done(base: str) -> str:
            if caps:  # polish-1: a word in CAPITALS keeps its capitals ("VİKTOR" stays, not "Viktor")
                base = _upper(base, self.lang)
            return lead + base + end + tail

        fixed = self.fixes.get(_fold(stem, self.lang))
        if fixed:
            return done(fixed)
        exact = self._single.get(_fold(stem, self.lang))
        if exact:
            return word if exact == stem else done(exact)
        if self.lang == "tr" and not apos and not caps and not _common(core, "tr"):
            # "vandalla" / "reynayı": a name + a Turkish ending -> "Vandal'la", "Reyna'yı"
            for s in TR_SUFFIXES:
                if len(core) - len(s) < 3 or not _fold(core, "tr").endswith(_fold(s, "tr")):
                    continue
                base = core[: len(core) - len(s)]
                name = self.fixes.get(_fold(base, "tr")) or self._near(base)
                if name and name.lower() in _english_game_words():
                    continue  # polish-1: an English game word never gets a Turkish ending split off ("KİL'L")
                if name and (name[:1].isupper() or name != base):
                    return lead + name + "'" + core[len(base):] + tail
        if caps:
            return word  # polish-1: no guessing on a word in CAPITALS (it may carry an ending: "VİKTORU")
        got = self._near(stem)
        if got is not None and got != stem:
            return done(got)
        return word

    def correct(self, words: list[dict]) -> list[dict]:
        """Copies of the words with names / slang spelled right ("orig" keeps Whisper's text)."""
        out = [dict(w) for w in words]
        # multi-word names first ("zero dem" -> "Zero Dam"), word by word so the times stay
        multi = [t.split() for t in self.terms if " " in t and len(t.split()) <= 3]
        for i in range(len(out)):
            for parts in multi:
                n = len(parts)
                if i + n > len(out):
                    continue
                cores = [_EDGE.sub("", out[i + k]["word"]) for k in range(n)]
                if not all(cores):
                    continue
                same = [_fold(c, self.lang) == _fold(p, self.lang) for c, p in zip(cores, parts)]
                close = [s or _one_off(sound_key(_fold(c, self.lang)), sound_key(_fold(p, self.lang)))
                         or SequenceMatcher(None, _fold(c, self.lang), _fold(p, self.lang)).ratio() >= 0.75
                         for s, c, p in zip(same, cores, parts)]
                if all(close) and sum(same) >= max(1, n - 1) and any(c != p for c, p in zip(cores, parts)):
                    for k, p in enumerate(parts):
                        w = out[i + k]
                        if _EDGE.sub("", w["word"]) != p:
                            w.setdefault("orig", w["word"])
                            w["word"] = w["word"].replace(_EDGE.sub("", w["word"]), p)
        for w in out:
            new = self.correct_word(w["word"])
            if new != w["word"]:
                w.setdefault("orig", w["word"])
                w["word"] = new
        return out


def build(game: str | None, lang: str | None) -> Vocab:
    lists = user_lists()
    mine = list(lists.get(game or "", [])) + list(lists.get("all", []))
    try:
        from .titles.glossary import user_terms

        mine += user_terms(lang or "")
    except Exception:  # noqa: BLE001
        pass
    base = builtin(lang or "") if lang else {"terms": [], "fix": {}}
    fixes = {_fold(k, lang): v for k, v in base["fix"].items()}
    names = game_terms(game, lang)
    slang = list(dict.fromkeys(game_phrases(game, lang) + base["terms"]))
    return Vocab(game=game, lang=lang, mine=clean_terms(list(dict.fromkeys(mine))), names=names,
                 slang=[t for t in slang if t not in mine and t not in names], fixes=fixes)


def project_game(project) -> str | None:
    """The project's game id without reading the whole transcript: your choice, the cached detection,
    else the title / Kick category."""
    try:
        meta = project.load_meta()
    except Exception:  # noqa: BLE001
        return None
    choice = meta.get("game") or "auto"
    if isinstance(choice, dict):
        choice = choice.get("id") or "auto"
    if choice == "other":
        return None
    if choice != "auto":
        return str(choice)
    cached = (meta.get("game_detect") or {}).get("game")
    if cached:
        return cached
    try:
        from .game import detect

        hint = " ".join(t for t in (meta.get("title", ""), (meta.get("source") or {}).get("category") or "") if t)
        return detect(hint, None)[0]
    except Exception:  # noqa: BLE001
        return None


def for_project(project, lang: str | None) -> Vocab:
    return build(project_game(project), lang)


def learn(new: str, game: str | None) -> bool:
    """A word you typed in a one-tap fix: into this game's list (all games when the game is unknown)."""
    word = " ".join(str(new).split())[:60]
    if not word:
        return False
    raw = config.get("caption_vocab") or {}
    raw = dict(raw) if isinstance(raw, dict) else {}
    key = game or "all"
    cur = clean_terms(list(raw.get(key) or []))
    if word in cur:
        return False
    raw[key] = (cur + [word])[-MAX_TERMS:]
    config.update(caption_vocab=raw)
    return True

"""My style guide (1.2.123): the creator's own written style guide (a .md / .txt file) turned into rules.

The creator uploads their channel guide once (Settings > My style > "Upload a style file"). The file is read as
DATA only (never run, never sent anywhere, never logged): a plain parser picks out what the app can use and the
creator sees a summary before anything is saved:

  socials       the fixed social block (links) under every description
  people        friends / team names (used only when the clip, the match data, the project name or the creator's
                note names them)
  labels        the game labels of long-video titles ("(GAME NAME)"), per game
  hashtags      the fixed hashtag core per game (+ the Shorts core)
  tags          the fixed YouTube Studio tags of the "example structure" line (slots like [Champion] stay out)
  cta / sign-off / comment line   the description's fixed sentences ("[question]" = the clip's own question)
  numbers       title count, emojis, length, hashtag / tag counts, hook words (the guide's own numbers, clamped)
  examples      the reference examples: titles, descriptions, hooks, end questions; RHYTHM ONLY, never copied

Kept in <settings>/style/guide.json (user data, never in the repo); the first save backs up the style folder's
files into style/backup-<time>/. "My style" on (guide["enabled"]) applies it to texts in the guide's language
only (Turkish for a Turkish guide); off, everything is exactly as without a guide. The format (capitals, emoji
count, game label, hashtags, social block) is applied by code (titles/guidewrite.py), never left to the AI.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .. import config

VERSION = 1
MAX_BYTES = 256_000
MAX_EXAMPLES = 24
_lock = threading.RLock()

# the guide's numbers when it gives none (and the ranges a number is clamped to)
DEFAULTS = {"long_titles": 4, "long_emojis": 2, "long_len": [55, 85], "short_titles": 4, "short_emojis": [1, 2],
            "hashtags": [10, 11], "tags": [12, 14], "hook_words": [3, 5], "short_hook": 40}
CLAMP = {"long_titles": (3, 5), "short_titles": (3, 5), "long_emojis": (0, 3), "short_emojis": (0, 3),
         "long_len": (20, 100), "hashtags": (3, 15), "tags": (5, 20), "hook_words": (2, 8), "short_hook": (20, 60)}
TAGS_CHARS = 500       # YouTube's limit for all tags together
TITLE_LIMIT = 100
# words never written in a generated text while the guide is on (owner rule 13.2)
BANNED = ("terör", "terörist", "terror")

URL_RE = re.compile(r"https?://[^\s<>\"'`)]+")
HASHTAG_RE = re.compile(r"(?<![\w#])#[^\W_][\w]*", re.UNICODE)
TICK_RE = re.compile(r"`([^`\n]{1,300})`")
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")
LINE_MAX = 500  # a longer line is no rule: cut, so no pattern below ever runs long


# ------------------------------------------------------------------ storage


def folder() -> Path:
    return config.config_dir() / "style"


def path() -> Path:
    return folder() / "guide.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read() -> dict:
    p = path()
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def exists() -> bool:
    return path().is_file()


def load() -> dict:
    """The saved guide, cleaned ({} when there is none)."""
    with _lock:
        d = _read()
        return clean(d) if d else {}


def on(lang: str | None) -> dict | None:
    """The guide when it applies to texts in `lang` (saved, switched on, the guide's own language)."""
    g = load()
    if not g or not g.get("enabled"):
        return None
    if not lang or lang != g.get("lang"):  # an unknown language is no match
        return None
    return g


def digest() -> str:
    """Part of the text caches' keys while the guide is on."""
    g = load()
    if not g or not g.get("enabled"):
        return "-"
    keep = {k: v for k, v in g.items() if k not in ("saved_at", "enabled")}
    return hashlib.sha1(json.dumps([VERSION, keep], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:10]


def backup() -> Path | None:
    """Copies the style folder's JSON files into style/backup-<time>/ (before the guide changes anything)."""
    src = folder()
    files = [p for p in src.glob("*.json") if p.is_file()] if src.is_dir() else []
    if not files:
        return None
    dst = src / ("backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    n = 1
    while dst.exists():
        n += 1
        dst = dst.with_name(dst.name.split("_")[0] + f"_{n}")
    dst.mkdir(parents=True)
    for p in files:
        shutil.copy2(p, dst / p.name)
    return dst


def _write(d: dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def save(parsed: dict, enabled: bool = True) -> dict:
    """Saves a parsed guide (what the creator confirmed), after backing up the style folder."""
    with _lock:
        backup()
        out = clean({**parsed, "enabled": bool(enabled), "saved_at": _now()})
        _write(out)
        return out


def set_enabled(value: bool) -> dict:
    with _lock:
        d = _read()
        if not d:
            return {}
        d["enabled"] = bool(value)
        out = clean(d)
        _write(out)
        return out


# ------------------------------------------------------------------ cleaning


def _line(v, n: int = 300) -> str:
    return " ".join(CTRL_RE.sub("", str(v or "")).split())[:n]


def _block(v, n: int = 1500) -> str:
    lines = [CTRL_RE.sub("", ln).rstrip() for ln in str(v or "").replace("\r", "").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines).strip())[:n]


def _tag(h) -> str:
    w = re.sub(r"[^\w]", "", str(h or "").replace("#", ""), flags=re.UNICODE)[:40]
    return f"#{w}" if w else ""


def _tags(v, n: int = 20) -> list[str]:
    out: list[str] = []
    for h in v or []:
        t = _tag(h)
        if t and t.casefold() not in {o.casefold() for o in out}:
            out.append(t)
    return out[:n]


def _range(v, key: str) -> list[int]:
    lo, hi = CLAMP[key]
    d = DEFAULTS[key]
    try:
        a, b = (int(v[0]), int(v[1])) if isinstance(v, (list, tuple)) else (int(v), int(v))
    except (TypeError, ValueError, IndexError):
        a, b = (d[0], d[1]) if isinstance(d, list) else (d, d)
    a, b = max(lo, min(hi, a)), max(lo, min(hi, b))
    return [min(a, b), max(a, b)]


def _num(v, key: str) -> int:
    lo, hi = CLAMP[key]
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return int(DEFAULTS[key])


def _gid(v) -> str:
    return re.sub(r"[^a-z0-9_]", "", str(v or "").lower())[:40]


def _clean_example(e: dict) -> dict | None:
    if not isinstance(e, dict):
        return None
    titles = [_line(t, TITLE_LIMIT + 30) for t in e.get("titles") or [] if _line(t)][:6]
    out = {"format": "short" if e.get("format") == "short" else "long", "game": _gid(e.get("game")),
           "topic": _line(e.get("topic"), 120), "titles": titles,
           "description": _block(e.get("description"), 2500), "hashtags": _tags(e.get("hashtags")),
           "tags": [_line(t, 80) for t in e.get("tags") or [] if _line(t)][:20],
           "hook": _line(e.get("hook"), 80), "cta": _line(e.get("cta"), 140)}
    return out if titles or out["description"] or out["hook"] else None


def clean(d: dict) -> dict:
    d = d if isinstance(d, dict) else {}
    r = d.get("rules") if isinstance(d.get("rules"), dict) else {}
    rules = {"long_titles": _num(r.get("long_titles", DEFAULTS["long_titles"]), "long_titles"),
             "short_titles": _num(r.get("short_titles", DEFAULTS["short_titles"]), "short_titles"),
             "long_emojis": _num(r.get("long_emojis", DEFAULTS["long_emojis"]), "long_emojis"),
             "short_emojis": _range(r.get("short_emojis", DEFAULTS["short_emojis"]), "short_emojis"),
             "long_len": _range(r.get("long_len", DEFAULTS["long_len"]), "long_len"),
             "hashtags": _range(r.get("hashtags", DEFAULTS["hashtags"]), "hashtags"),
             "tags": _range(r.get("tags", DEFAULTS["tags"]), "tags"),
             "hook_words": _range(r.get("hook_words", DEFAULTS["hook_words"]), "hook_words"),
             "short_hook": _num(r.get("short_hook", DEFAULTS["short_hook"]), "short_hook")}
    labels = {}
    for k, v in (d.get("labels") or {}).items():
        ls = [_line(x, 40).upper() for x in (v if isinstance(v, list) else [v]) if _line(x)]
        ls = [x if x.startswith("(") else f"({x.strip('()')})" for x in ls][:3]
        if _gid(k) and ls:
            labels[_gid(k)] = ls
    cores = {_gid(k): _tags(v, 12) for k, v in (d.get("hashtag_cores") or {}).items() if _gid(k) and _tags(v)}
    shorts = {_gid(k): _tags(v, 12) for k, v in (d.get("shorts_cores") or {}).items() if _gid(k) and _tags(v)}
    ex = [c for c in (_clean_example(e) for e in d.get("examples") or []) if c][:MAX_EXAMPLES]
    socials = "\n".join(ln for ln in _block(d.get("socials")).split("\n") if ln.strip())[:1500]
    people = [n for n in dict.fromkeys(_line(x, 40) for x in d.get("people") or []) if n and len(n) >= 2][:12]
    cta = _line(d.get("cta_long"), 300)
    if cta and "{question}" not in cta:
        cta = ""
    return {"version": VERSION, "enabled": bool(d.get("enabled", False)), "lang": _line(d.get("lang") or "tr", 5) or "tr",
            "source_name": _line(d.get("source_name"), 120), "saved_at": _line(d.get("saved_at"), 40),
            "channel_name": _line(d.get("channel_name"), 60), "channel_tag": _tag(d.get("channel_tag")),
            "socials": socials, "people": people, "games": [g for g in dict.fromkeys(_gid(x) for x in d.get("games") or []) if g],
            "labels": labels, "hashtag_cores": cores, "shorts_cores": shorts,
            "fixed_tags": [_line(t, 80) for t in d.get("fixed_tags") or [] if _line(t)][:16],
            "cta_long": cta, "sign_off": _line(d.get("sign_off"), 60), "shorts_comment": _line(d.get("shorts_comment"), 80),
            "short_titles": [_line(t, TITLE_LIMIT + 30) for t in d.get("short_titles") or [] if _line(t)][:12],
            "hooks": [_line(t, 80) for t in d.get("hooks") or [] if _line(t)][:12],
            "ctas": [_line(t, 140) for t in d.get("ctas") or [] if _line(t)][:12],
            "rules": rules, "examples": ex}


# ------------------------------------------------------------------ parsing


def _fold(text: str) -> str:
    t = str(text or "").replace("İ", "i").replace("I", "ı").lower()
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch))
    return t.replace("ı", "i")


def _sections(text: str, level: int) -> list[tuple[str, str]]:
    """[(heading, body)] split at headings of exactly this level ("## ...")."""
    mark = "#" * level
    rx = re.compile(rf"^{mark}(?!#)[ \t]*(\S.*?)[ \t]*$", re.M)
    hits = list(rx.finditer(text))
    out = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        out.append((m.group(1).strip(), text[m.end():end]))
    return out


def tag_game(tag: str) -> str | None:
    """The game a hashtag belongs to ("#LoLTR" -> lol, "#BF6TR" -> battlefield_6), None for a general one."""
    from . import mytemplate

    t = _fold(tag.lstrip("#"))
    best = None
    for gid, g in mytemplate.GAMES.items():
        for a in g["aliases"] + [g["tag"].lstrip("#")]:
            k = re.sub(r"[^a-z0-9]", "", _fold(a))
            if len(k) >= 3 and t.startswith(k) and (best is None or len(k) > best[1]):
                best = (gid, len(k))
    return best[0] if best else None


def text_game(text: str) -> str | None:
    from . import mytemplate

    g = mytemplate.detect_game(text)
    if g:
        return g
    for h in HASHTAG_RE.findall(text or ""):
        if (g := tag_game(h)) is not None:
            return g
    return None


def _ints(rx: str, text: str) -> list[int] | None:
    m = re.search(rx, text, re.I)
    return [int(x) for x in m.groups() if x is not None] if m else None


def _detect_lang(text: str) -> str:
    low = text.lower()
    tr = len(re.findall(r"[ığşİ]", text)) + 3 * len(re.findall(r"\b(?:ve|bir|için|başlık|açıklama|ile)\b", low))
    en = 3 * len(re.findall(r"\b(?:the|and|title|description|with|for)\b", low))
    return "tr" if tr > 0 and tr >= en else "other"


def _socials(text: str) -> str:
    for m in re.finditer(r"```[^\n]*\n(.*?)```", text, re.S):
        body = m.group(1)
        lines = [ln.strip() for ln in body.split("\n") if ln.strip()]
        if lines and sum(bool(URL_RE.search(ln)) for ln in lines) >= 1 and len(lines) <= 14:
            return "\n".join(ln for ln in lines if URL_RE.search(ln) or len(ln) <= 80)
    run: list[str] = []
    for ln in text.split("\n"):
        s = ln.strip().lstrip("*-• ").strip()
        if URL_RE.search(s):
            run.append(s)
        elif run:
            break
    return "\n".join(run)


def _people(text: str) -> list[str]:
    out: list[str] = []
    for m in re.finditer(r"^[*\- \t]*(?:Ekip|Arkada[şs]|Friends|Team|Crew)[^:\n]*:[* \t]*(.+)$", text, re.M | re.I):
        rest = m.group(1)
        out += re.findall(r"([A-ZÇĞİÖŞÜ][\wçğıöşüÇĞİÖŞÜ]{1,30})\s*\(", rest)
        if not out:
            out += [w.strip() for w in re.split(r"[,;]", rest) if re.fullmatch(r"[A-ZÇĞİÖŞÜ][\wçğıöşü]{1,30}", w.strip())]
    return list(dict.fromkeys(out))


def _channel(text: str) -> str:
    m = re.search(r"(?:Kanal Sahibi|Channel owner|Channel)\s*:?\**\s*:?\s*([^\n(]+)", text, re.I)
    return _line(m.group(1).strip(" *:"), 60) if m else ""


def _labels(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for m in re.finditer(r"`(\([A-ZÇĞİÖŞÜ0-9 ][A-ZÇĞİÖŞÜ0-9 .'’:-]{1,36}\))`", text):
        lab = m.group(1)
        g = text_game(lab.strip("()"))
        if g and lab not in out.setdefault(g, []):
            out[g].append(lab)
    # labels written at the end of example titles ("... 🔥 (GAME NAME)")
    for m in re.finditer(r"(\([A-ZÇĞİÖŞÜ0-9][A-ZÇĞİÖŞÜ0-9 ]{0,40}\))`?[ \t]*$", text, re.M):
        lab = m.group(1)
        g = text_game(lab.strip("()"))
        if g and lab not in out.setdefault(g, []):
            out[g].append(lab)
    return {k: v[:3] for k, v in out.items() if v}


def _cores(text: str, word: str) -> dict[str, list[str]]:
    """Hashtag cores per game from the lines that name them ("... core: `#A #B` (or `#C #D`) + `#E`")."""
    out: dict[str, list[str]] = {}
    for ln in text.split("\n"):
        if not re.search(word, ln, re.I):
            continue
        tags = HASHTAG_RE.findall(ln)
        if len(tags) < 2:
            continue
        games = [g for g in dict.fromkeys(tag_game(t) for t in tags) if g]
        shared = [t for t in tags if tag_game(t) is None]
        if not games:
            g = text_game(ln)
            games = [g] if g else []
        for g in games:
            own = [t for t in tags if tag_game(t) == g]
            out[g] = _tags(own + shared + out.get(g, []), 12)
    return out


def _fixed_tags(text: str) -> list[str]:
    m = re.search(r"(?:Örnek yapı|Example structure)[^`]*`([^`]+)`", text, re.I)
    if not m:
        return []
    out = []
    for part in m.group(1).split(","):
        p = _line(part, 80)
        if p and "[" not in p and "]" not in p:
            out.append(p)
    return out


def _between(text: str, start: str, stops: str = r"\n\s*\*\s*\*\*|\n#{1,4}\s|\n---") -> str:
    m = re.search(start, text, re.I)
    if not m:
        return ""
    rest = text[m.end():]
    s = re.search(stops, rest)
    return rest[: s.start()] if s else rest


def _quote_block(body: str) -> str:
    lines = []
    for ln in body.split("\n"):
        s = ln.strip()
        if s.startswith(">"):
            lines.append(s.lstrip(">").strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _example(head: str, body: str) -> dict:
    titles = []
    tb = _between(body, r"\*\*\s*(?:Başlıklar|Başlık|Titles?)\s*:?\s*\*\*\s*:?")
    for ln in tb.split("\n"):
        ts = TICK_RE.findall(ln)
        if ts:
            titles.append(ts[0])
    desc = _quote_block(_between(body, r"\*\*\s*(?:Açıklama|Description)\s*:?\s*\*\*\s*:?"))
    hashtags = HASHTAG_RE.findall(" ".join(TICK_RE.findall(_between(body, r"\*\*\s*(?:Hashtagler|Hashtags?)\s*:?\s*\*\*\s*:?"))))
    tags_line = " ".join(TICK_RE.findall(_between(body, r"\*\*\s*(?:Etiketler|Tags)\s*:?\s*\*\*\s*:?")))
    tags = [t.strip() for t in tags_line.split(",") if t.strip()]
    hook = (TICK_RE.findall(_between(body, r"\*\*[^*\n]*(?:Kanca|Hook)[^*\n]*\*\*\s*:?")) or [""])[0]
    cta = (TICK_RE.findall(_between(body, r"\*\*[^*\n]*(?:CTA|Soru|Question)[^*\n]*\*\*\s*:?")) or [""])[0]
    short = bool(re.search(r"shorts?", head, re.I)) or any(re.search(r"#shorts?\b", t, re.I) for t in titles)
    game = text_game(" ".join(titles + hashtags + [head]))
    return {"format": "short" if short else "long", "game": game or "", "topic": head.split(":", 1)[-1].strip(),
            "titles": titles, "description": desc, "hashtags": hashtags, "tags": tags, "hook": hook, "cta": cta}


def parse(raw: bytes | str, name: str = "") -> dict:
    """The guide file -> a guide dict (not saved). Raises ValueError for a file that is not a text guide."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_BYTES:
            raise ValueError("too_big")
        if b"\x00" in raw[:4096]:
            raise ValueError("not_text")
        text = raw.decode("utf-8-sig", errors="replace")
    else:
        text = str(raw)[:MAX_BYTES]
    text = CTRL_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = "\n".join(ln[:LINE_MAX] for ln in text.split("\n"))
    if len(text.strip()) < 40:
        raise ValueError("empty")
    lang = _detect_lang(text)
    if lang != "tr":  # the format rules, prompts and fixed words are Turkish: never a guide that can't apply
        raise ValueError("not_turkish")
    secs2 = _sections(text, 2)
    long_s = next((b for h, b in secs2 if re.search(r"uzun|long", h, re.I)), "")
    short_s = next((b for h, b in secs2 if re.search(r"shorts?", h, re.I) and not re.search(r"uzun|long", h, re.I)), "")
    ex_s = next((b for h, b in secs2 if re.search(r"örnek|example", h, re.I)), "")
    rules: dict = {}
    if long_s:
        if (v := _ints(r"(\d+)\s*(?:farklı\s*)?(?:varyasyon|title|başlık)", long_s)):
            rules["long_titles"] = v[0]
        if (v := _ints(r"(\d+)\s*adet\s*emoji|(\d+)\s*emoji", long_s)):
            rules["long_emojis"] = v[0]
        if (v := _ints(r"(\d+)\s*[-–]\s*(\d+)\s*(?:karakter|characters?)", long_s)):
            rules["long_len"] = v[:2]
        hs = _between(long_s, r"Hashtag", r"\n#{1,4}\s")
        if (v := _ints(r"(\d+)\s*[-–]\s*(\d+)\s*adet|(\d+)\s*[-–]\s*(\d+)\s*hashtags?", hs)):
            rules["hashtags"] = v[:2]
        ts = _between(long_s, r"(?:Etiket|Tags)", r"\n#{1,4}\s")
        if (v := _ints(r"(\d+)\s*[-–]\s*(\d+)\s*(?:adet|tags?)", ts)):
            rules["tags"] = v[:2]
    if short_s:
        if (v := _ints(r"\((\d+)\s*varyasyon|(\d+)\s*varyasyon", short_s)):
            rules["short_titles"] = v[0]
        if (v := _ints(r"(\d+)\s*[-–]\s*(\d+)\s*emoji", short_s)):
            rules["short_emojis"] = v[:2]
        if (v := _ints(r"(?:Maksimum|max(?:imum)?)\s*(\d+)\s*[-–]\s*(\d+)\s*(?:kelime|words?)|(\d+)\s*[-–]\s*(\d+)\s*(?:kelime|words?)", short_s)):
            rules["hook_words"] = v[:2]
    examples = []
    for head, body in _sections(ex_s or text, 3):
        if ex_s or re.search(r"örnek|example", head, re.I):
            e = _example(head, body)
            if e["titles"] or e["description"]:
                examples.append(e)
    short_titles = [t for t in TICK_RE.findall(_between(short_s, r"Başlık|Titles?", r"\n#{1,4}\s"))
                    if len(t) >= 15 and not t.startswith("#")]
    hooks = TICK_RE.findall(_between(short_s, r"(?:Kanca|Hook)", r"\n\s*\*\s*\*\*"))
    ctas = [c for c in TICK_RE.findall(_between(short_s, r"Son[^\n]*(?:CTA|Yorum Tetikleyici)|Last[^\n]*(?:CTA|question)",
                                                  r"\n#{1,4}\s|\n---")) if c.rstrip().endswith(("?", "؟"))]
    cta_long = ""
    m = re.search(r"(?:Şablon|Template)\s*:?\**\s*:?\s*`([^`]+)`", text, re.I)
    if m:
        cta_long = re.sub(r"\[[^\]]{2,60}\]", "{question}", m.group(1), count=1)
    sign = re.search(r"\*\*\"?([^*\"\n]{0,30}seyirler!?)\"?\*\*|\"([^\"\n]{0,30}(?:seyirler|enjoy the video)!?)\"", text, re.I)
    sign_off = _line((sign.group(1) or sign.group(2)) if sign else "", 60)
    sc = re.search(r"`([^`\n]{4,60}👇[^`\n]{0,8})`", short_s or "")
    games = []
    for ln in text.split("\n"):
        if re.search(r"Ana Oyun|Main game|Games", ln, re.I):
            for part in re.split(r"[+,()/]", ln.split(":", 1)[-1]):
                g = text_game(part)
                if g and g not in games:
                    games.append(g)
    people = _people(text)
    channel = _channel(text)
    cores = _cores(text, r"çekirdek|core")
    shorts_cores = _cores(short_s, r"Shorts Hashtag|Shorts hashtags")
    all_tags = [t for v in cores.values() for t in v]
    channel_tag = ""
    if channel:
        want = re.sub(r"[^\w]", "", _fold(channel.split("(")[0]))
        channel_tag = next((t for t in all_tags if re.sub(r"[^\w]", "", _fold(t.lstrip("#"))) == want), "")
    g = {"lang": lang, "source_name": name, "channel_name": channel.split("(")[0].strip(), "channel_tag": channel_tag,
         "socials": _socials(text), "people": people, "games": games or list(cores), "labels": _labels(text),
         "hashtag_cores": cores, "shorts_cores": shorts_cores, "fixed_tags": _fixed_tags(text),
         "cta_long": cta_long, "sign_off": sign_off, "shorts_comment": sc.group(1) if sc else "",
         "short_titles": short_titles, "hooks": hooks, "ctas": ctas, "rules": rules, "examples": examples}
    return clean(g)


def summary(g: dict) -> dict:
    """What the app read from the file (shown before saving, and on the card)."""
    if not g:
        return {}
    from . import mytemplate

    names = {k: v["name"] for k, v in mytemplate.GAMES.items()}
    r = g["rules"]
    missing = [k for k in ("socials", "hashtag_cores", "cta_long", "sign_off") if not g.get(k)]
    return {"lang": g["lang"], "source_name": g["source_name"], "saved_at": g["saved_at"], "enabled": g["enabled"],
            "channel_name": g["channel_name"], "channel_tag": g["channel_tag"],
            "socials": [ln for ln in g["socials"].split("\n") if ln.strip()], "people": g["people"],
            "games": [names.get(x, x) for x in g["games"]],
            "labels": [lab for v in g["labels"].values() for lab in v],
            "hashtag_cores": {names.get(k, k): v for k, v in g["hashtag_cores"].items()},
            "fixed_tags": len(g["fixed_tags"]), "cta": bool(g["cta_long"]), "cta_text": g["cta_long"], "sign_off": g["sign_off"],
            "shorts_comment": g["shorts_comment"],
            "examples": {"long": sum(e["format"] == "long" for e in g["examples"]),
                         "short": sum(e["format"] == "short" for e in g["examples"]),
                         "hooks": len(g["hooks"]) + sum(bool(e["hook"]) for e in g["examples"]),
                         "questions": len(g["ctas"]) + sum(bool(e["cta"]) for e in g["examples"])},
            "rules": {"long_titles": r["long_titles"], "long_emojis": r["long_emojis"], "long_len": r["long_len"],
                      "short_titles": r["short_titles"], "short_emojis": r["short_emojis"], "hashtags": r["hashtags"],
                      "tags": r["tags"], "hook_words": r["hook_words"]},
            "missing": missing}


# ------------------------------------------------------------------ sharing

SHORTS_RE = re.compile(r"\s*#(?:youtube)?shorts?(?![\w])", re.I)


def plain_title(title: str) -> str:
    """The title without "#shorts" (Instagram, TikTok, the cover) and without markdown."""
    return " ".join(SHORTS_RE.sub(" ", str(title or "")).replace("**", "").split())[:TITLE_LIMIT]


def youtube_title(title: str) -> str:
    """The guide's YouTube Shorts title: the title + "#shorts" at the end (left out when it would pass 100)."""
    t = plain_title(title)
    return f"{t} #shorts" if t and len(t) + 8 <= TITLE_LIMIT else t


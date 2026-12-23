"""1.2.104 style profiles: how gaming Shorts / TikToks are titled in each of the app's 12 languages.

The data (style_profiles.json, next to this file) was measured from real, much-watched LoL / FPS Shorts
channels of each language (docs/research/style-profiles/collect.py: public YouTube pages read with
yt-dlp, no account, no API key; sources and date are in the file). It holds numbers and patterns only,
never another creator's titles.

Order (generation and the local fixes):
  1. the creator's own channel style (channelstyle.py, read from their YouTube channel), when it has
     enough Shorts and is written in the clip's language;
  2. else the content language's profile here;
  3. else the "en" profile.

measure() is the one way titles are counted (the research script and the creator's channel use it, so
the two are compared like for like). rules() gives the numbers the local fixes need (case, emojis,
length), prompt_block() the same as plain rules for the local LLM, platform() the per-platform caption
rules (YouTube title / description, TikTok, Instagram Reels).
"""

from __future__ import annotations

import functools
import json
import re
import statistics
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parent / "style_profiles.json"
LANGS = ("en", "tr", "es", "pt", "de", "fr", "hu", "ru", "ar", "zh", "ja", "pl")
NO_CAPS = ("ar", "zh", "ja")
TITLE_LIMIT = 100
MIN_CHANNEL_SHORTS = 8  # fewer of the creator's own Shorts: the language profile decides

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌀-⏿]️?"
                   "(?:‍[\U0001F000-\U0001FAFF☀-➿⬀-⯿]️?)*")
HASHTAG = re.compile(r"(?<![\w#])#[^\W_][\w]*", re.UNICODE)
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)

# what every platform allows / rewards (the platforms' own help pages, see style_profiles.json "platforms")
PLATFORM_DEFAULTS = {
    "youtube_title": {"min": 30, "max": 55, "hard_max": 100, "emoji_max": 2},
    "youtube_description": {"hashtags_min": 2, "hashtags_max": 3, "hashtags_hard_max": 15, "shorts_tag": True},
    "tiktok": {"hook_max": 80, "min": 100, "max": 150, "hashtags_min": 3, "hashtags_max": 5,
               "banned": ["fyp", "foryou", "foryoupage", "viral", "fy", "parati", "pourtoi", "fürdich", "xyzbca"]},
    # Instagram allows at most 5 hashtags per caption since Dec 2025 (style_profiles.json platforms_sources)
    "reels": {"hook_max": 80, "min": 80, "max": 160, "hashtags_min": 3, "hashtags_max": 5,
              "banned": ["fyp", "foryou", "foryoupage", "viral", "explore", "explorepage", "reels", "instagood"]},
}


# ------------------------------------------------------------------ measuring


def emojis(text: str) -> list[str]:
    return EMOJI.findall(text or "")


def core(text: str) -> str:
    """The title without hashtags and emojis, spaces tidied."""
    t = HASHTAG.sub(" ", text or "")
    t = EMOJI.sub(" ", t)
    return " ".join(t.split()).strip(" |-")


def caps_kind(text: str) -> str:
    """'upper' (the whole title in capitals), 'emphasis' (1-3 words in capitals), 'normal'."""
    body = core(text)
    letters = [c for c in body if c.isalpha() and c.lower() != c.upper()]
    if len(letters) < 4:
        return "normal"
    if sum(c.isupper() for c in letters) / len(letters) >= 0.8:
        return "upper"
    loud = [w for w in WORD.findall(body) if len(w) >= 3 and w.isupper()]
    return "emphasis" if loud else "normal"


def emoji_place(text: str) -> str:
    t = HASHTAG.sub("", text or "").strip()
    found = list(EMOJI.finditer(t))
    if not found:
        return "none"
    if found[0].start() == 0:
        return "start"
    if all(m.end() >= len(t.rstrip()) - 8 for m in found):
        return "end"
    return "middle"


def _q(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, round(p * (len(xs) - 1))))
    return float(xs[k])


def measure(titles: list[str], descriptions: list[str] | None = None, lang: str = "en") -> dict:
    """The numbers of a set of titles (+ descriptions): what a style profile stores."""
    titles = [t for t in (str(x or "").strip() for x in titles) if t]
    n = len(titles)
    if not n:
        return {"n": 0}
    lens = [len(core(t)) for t in titles]
    caps = Counter(caps_kind(t) for t in titles)
    em = [len(emojis(t)) for t in titles]
    place = Counter(emoji_place(t) for t in titles)
    tags = [len(HASHTAG.findall(t)) for t in titles]

    def share(f) -> float:
        return round(sum(1 for t in titles if f(t)) / n, 3)

    out = {
        "n": n,
        "length": {"mean": round(statistics.mean(lens), 1), "p25": _q(lens, 0.25), "median": _q(lens, 0.5),
                   "p75": _q(lens, 0.75)},
        "caps": {k: round(caps.get(k, 0) / n, 3) for k in ("upper", "emphasis", "normal")},
        "emoji": {"mean": round(statistics.mean(em), 2), "none": round(em.count(0) / n, 3),
                  "three_plus": round(sum(1 for x in em if x >= 3) / n, 3),
                  "place": {k: round(place.get(k, 0) / n, 3) for k in ("end", "start", "middle", "none")}},
        "hashtags_in_title": {"mean": round(statistics.mean(tags), 2), "share": share(lambda t: bool(HASHTAG.search(t)))},
        "ends": {"bang": share(lambda t: core(t).endswith(("!", "！"))),
                 "question": share(lambda t: core(t).rstrip("!！").endswith(("?", "？", "؟"))),
                 "none": share(lambda t: not core(t).endswith(("!", "?", "！", "？", "؟", ".", "…")))},
        "marks": {"double_bang": share(lambda t: bool(re.search(r"[!！]{2,}|\?!|!\?", t))),
                  "dash": share(lambda t: "—" in t or "–" in t),
                  "pipe": share(lambda t: "|" in t),
                  "ellipsis": share(lambda t: "..." in t or "…" in t),
                  "quote": share(lambda t: bool(re.search(r"[\"“”«»「」]", t)))},
    }
    if descriptions:
        ds = [d for d in (str(x or "").strip() for x in descriptions) if d]
        if ds:
            dl = [len(d) for d in ds]
            dt = [len(HASHTAG.findall(d)) for d in ds]
            top = Counter(h.lower() for d in ds for h in HASHTAG.findall(d))
            out["description"] = {"n": len(ds), "length_median": _q(dl, 0.5), "hashtags_median": _q(dt, 0.5),
                                  "hashtags_p75": _q(dt, 0.75), "top_hashtags": [h for h, _c in top.most_common(12)]}
    return out


# ------------------------------------------------------------------ the data


@functools.lru_cache(maxsize=1)
def _data() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"profiles": {}}


def get(lang: str | None) -> dict:
    """The language's measured profile ({} when the data file has none: the defaults below then hold)."""
    p = (_data().get("profiles") or {})
    return dict(p.get(lang or "en") or p.get("en") or {})


def _channel_stats(lang: str | None) -> dict | None:
    """The creator's own Shorts, measured the same way (None: no channel style, too few Shorts, other language)."""
    try:
        from .. import channelstyle

        if not channelstyle.applies(lang):
            return None
        vids = list((channelstyle.cached_videos() or {}).get("videos") or [])
    except Exception:  # noqa: BLE001 - no channel data
        return None
    vids = channelstyle.own_videos(vids)  # 1.2.122: the app's own uploads never count as the creator's style
    shorts = [str(v.get("title") or "") for v in vids if (v.get("format") or "") == "short"]
    shorts = [re.split(r"\s*(?:-›|->|→)\s*", t)[0] for t in shorts]
    if len(shorts) < MIN_CHANNEL_SHORTS:
        return None
    m = measure(shorts, [str(v.get("description") or "") for v in vids if (v.get("format") or "") == "short"], lang or "en")
    return m if m.get("n") else None


def _rules_from(m: dict, lang: str) -> dict:
    caps = m.get("caps") or {}
    if lang in NO_CAPS:
        case = "none"
    elif (caps.get("upper") or 0) >= 0.5:
        case = "upper"
    else:  # 1.2.104 rule: 1-2 key words in capitals at most (the measured "normal" titles allow that too)
        case = "emphasis"
    em = m.get("emoji") or {}
    mean = float(em.get("mean") or 0)
    emoji_max = 0 if (em.get("none") or 0) >= 0.85 else 1 if mean < 0.9 else 2
    ln = m.get("length") or {}
    lo = int(max(20, min(45, ln.get("p25") or 30)))
    hi = int(max(lo + 10, min(70, ln.get("p75") or 55)))
    return {"case": case, "emoji_max": emoji_max, "emoji_share": round(1 - float(em.get("none") or 0), 2),
            "emoji_place": max(("end", "start", "middle"), key=lambda k: (em.get("place") or {}).get(k, 0)),
            "len_lo": lo, "len_hi": hi, "len_median": int(ln.get("median") or (lo + hi) // 2),
            "bang_share": float((m.get("ends") or {}).get("bang") or 0),
            "question_share": float((m.get("ends") or {}).get("question") or 0),
            "hashtags_in_title": float((m.get("hashtags_in_title") or {}).get("share") or 0),
            # "?!" / "!!" is natural only where the creator / language really writes it that way
            "double_ok": float((m.get("marks") or {}).get("double_bang") or 0) >= 0.15,
            # 1.2.104 the spread, not only the average: real channels mix forms (vary() draws from these)
            "upper_share": float(caps.get("upper") or 0) if lang not in NO_CAPS else 0.0,
            "emoji_none": float(em.get("none") or 0),
            "emoji_two": round(max(0.0, min(1.0, mean / max(0.05, 1 - float(em.get("none") or 0)) - 1)), 2)}


def _template_rules(lang: str) -> dict | None:
    """The creator's own My style (template or example profile) for this language: its form wins (e.g. ALL CAPS
    + 2 emojis + "?!" when that is how the creator writes); the clichés are still filtered (titles.natural)."""
    try:
        from .. import channelstyle
        from . import style

        p = style.active(lang)
        if p is None:
            return None
        r = channelstyle.title_rules("short")
    except Exception:  # noqa: BLE001 - no My style: the next source decides
        return None
    case = "none" if lang in NO_CAPS else "upper" if r["case"] == "upper" else "emphasis"
    hi = int(r.get("emoji_hi", 2))
    return {**DEFAULT_RULES, "case": case, "emoji_max": hi, "emoji_share": 1.0 if r.get("emoji_lo", 0) else 0.5,
            "len_lo": 30, "len_hi": 70, "double_ok": True, "upper_share": 1.0 if case == "upper" else 0.0,
            "emoji_none": 0.0 if r.get("emoji_lo", 0) else 0.5, "emoji_two": 1.0 if r.get("emoji_lo", 0) >= 2 else 0.3,
            # the My style template ends every Shorts title in "#Shorts"; an example profile has no hashtags in titles
            "hashtags_in_title": 1.0 if p.get("template") else 0.0, "source": "template"}


DEFAULT_RULES = {"case": "emphasis", "emoji_max": 1, "emoji_share": 0.4, "emoji_place": "end", "len_lo": 30,
                 "len_hi": 55, "len_median": 42, "bang_share": 0.2, "question_share": 0.1, "hashtags_in_title": 0.3,
                 "double_ok": False, "upper_share": 0.0, "emoji_none": 0.6, "emoji_two": 0.1}


# 1.2.122 the modern form (phase 13; docs/research/style-profiles collect.py --lol: the LoL creator Shorts that do best
# against their own channel's median are 20-40 characters, sentence case, no emoji, no "?!"): the measured source still
# decides the rest, but never brings back ALL CAPS, 2 emojis or stacked marks. Only the creator's own explicit choice on
# the Channel style screen ("ALL CAPS") wins over it.
MODERN = {"len_lo": 20, "len_hi": 40, "short_max": 30, "emoji_max": 1, "emoji_none_min": 0.85, "caps_words": 1}


def modern(r: dict, lang: str, explicit_upper: bool = False) -> dict:
    out = dict(r)
    if explicit_upper and lang not in NO_CAPS:
        out.update(case="upper", upper_share=1.0)
    else:
        out.update(case="none" if lang in NO_CAPS else "emphasis", upper_share=0.0)
    em_none = max(MODERN["emoji_none_min"], float(r.get("emoji_none") or 0))
    lo, hi = (MODERN["len_lo"], MODERN["len_hi"]) if lang not in ("zh", "ja") else (8, 20)  # zh / ja count characters
    out.update(emoji_max=min(MODERN["emoji_max"], int(r.get("emoji_max", 1))), emoji_none=em_none,
               emoji_share=round(1 - em_none, 2), emoji_two=0.0, double_ok=False,
               len_lo=lo, len_hi=hi, len_median=(lo + hi) // 2,
               bang_share=min(0.15, float(r.get("bang_share") or 0)), hashtags_in_title=min(0.2, float(r.get("hashtags_in_title") or 0)),
               modern=True)
    return out


def explicit_upper(lang: str | None) -> bool:
    """The creator chose ALL CAPS for Shorts on the Channel style screen (their choice is kept)."""
    try:
        from .. import channelstyle

        return (channelstyle.active() or {}).get("edits", {}).get("case", {}).get("short", "auto") == "upper" \
            and (lang or "en") not in NO_CAPS
    except Exception:  # noqa: BLE001
        return False


def rules(lang: str | None, *, channel: bool = True) -> dict:
    """{case, emoji_max, len_lo, len_hi, ..., source}: the creator's channel first, else the language profile, both
    inside the modern form (1.2.122)."""
    lang = lang or "en"
    up = explicit_upper(lang) if channel else False
    return modern(_rules(lang, channel=channel), lang, up)


def _rules(lang: str, *, channel: bool = True) -> dict:
    """The measured rules before the modern form. 1.2.122: My style's template no longer sets the form (its ALL CAPS
    examples made every title ALL CAPS + 2 emojis); its words, hashtags and description still count elsewhere."""
    ch = _channel_stats(lang) if channel else None
    if ch:  # the creator's real Shorts (measured, without the app's own uploads)
        r = _rules_from(ch, lang)
        try:  # the creator's explicit choice on the Channel style screen wins over the counted case
            from .. import channelstyle

            want = (channelstyle.active() or {}).get("edits", {}).get("case", {}).get("short", "auto")
            if want in ("upper", "mixed") and lang not in NO_CAPS:
                r["case"] = "upper" if want == "upper" else "emphasis"
                r["upper_share"] = 1.0 if want == "upper" else 0.0
        except Exception:  # noqa: BLE001
            pass
        return {**r, "source": "channel"}
    prof = get(lang)
    if prof.get("titles", {}).get("n"):
        return {**_rules_from(prof["titles"], lang), "source": f"profile:{lang if (_data().get('profiles') or {}).get(lang) else 'en'}"}
    r = dict(DEFAULT_RULES)
    if lang in NO_CAPS:
        r["case"] = "none"
    return {**r, "source": "default"}


def platform(name: str, lang: str | None = None) -> dict:
    """Caption rules of one platform (youtube_title / youtube_description / tiktok / reels): the platform
    defaults, narrowed by what the language profile measured (never past the platform's hard limits)."""
    base = dict(PLATFORM_DEFAULTS[name])
    if name == "youtube_title":
        r = rules(lang)
        base.update({"min": r["len_lo"], "max": min(base["hard_max"] - 10, max(r["len_hi"], 35)),
                     "emoji_max": min(base["emoji_max"], r["emoji_max"]), "case": r["case"]})
    over = ((_data().get("profiles") or {}).get(lang or "en") or {}).get("platforms", {}).get(name) or {}
    for k, v in over.items():
        if k in base and isinstance(v, (int, float)) and isinstance(base[k], (int, float)):
            base[k] = v
        elif k in ("banned", "tags", "patterns") and isinstance(v, list):
            base[k] = list(dict.fromkeys([*(base.get(k) or []), *v]))
    if "hashtags_max" in base and "hashtags_hard_max" in base:
        base["hashtags_max"] = min(base["hashtags_max"], base["hashtags_hard_max"])
    return base


def prompt_block(lang: str | None) -> str:
    """The style rules as plain lines for the title / description prompts."""
    r = rules(lang)
    prof = get(lang)
    case = {"upper": "the whole title in CAPITAL letters (this channel / language writes them that way)",
            "emphasis": "normal sentence case with at most ONE key word in capitals (game terms like KDA, ACE are fine)",
            "normal": "normal sentence case, no words in capitals",
            "none": "this language has no capital letters"}[r["case"]]
    emo = ("no emoji" if r["emoji_max"] == 0 else
           f"at most {r['emoji_max']} emoji, only when it fits; about {int(r['emoji_share'] * 100)}% of real titles have one"
           + (f", usually at the {r['emoji_place']}" if r["emoji_place"] in ("end", "start") else ""))
    lines = [f"Length: {r['len_lo']}-{r['len_hi']} characters; short ones (under {MODERN['short_max']}) work best "
             f"(never more than {TITLE_LIMIT}).", f"Capitals: {case}.", f"Emojis: {emo}.",
             "The champion or the event comes in the first words.",
             "Only what really happens in the clip: no made-up numbers, names or results."]
    pats = prof.get("patterns") or []
    if pats:
        lines.append("How real creators in this language build them: " + "; ".join(pats[:5]) + ".")
    who = "the creator's own channel" if r["source"] == "channel" else "much-watched gaming Shorts in this language"
    return f"STYLE (measured from {who}):\n" + "\n".join(f"- {x}" for x in lines)


def sources() -> dict:
    d = _data()
    return {"collected": d.get("collected"), "method": d.get("method"),
            "languages": {k: (v.get("sources") or []) for k, v in (d.get("profiles") or {}).items()}}

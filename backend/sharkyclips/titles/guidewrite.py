"""Texts in the creator's own guide (1.2.123, titles/guide.py): titles, hook, description, hashtags, tags.

The AI only writes the WORDS, in small separate steps (title ideas + the on-screen hook; the description's
sentences); everything about the form is done here, by code:

  titles       N options (the guide's number, 4), ALL CAPS the Turkish way (İ / I, names kept), "!" / "?!", the
               guide's emoji count (long 2, Shorts 1-2) chosen from the moment, long videos 55-85 characters with
               the game label on the 1st and the 4th title, Shorts with the hook in the first 40 characters; never
               over 100 characters, never cut inside a word or an emoji; "#shorts" is added on YouTube only, when
               the clip is shared (multipost)
  hook         3-5 words in capitals + 1 emoji (the first seconds on screen)
  description  long: intro (+ 2 emojis), story ending in the guide's sign-off, the guide's like / subscribe line with
               THIS video's own question; Shorts: 1-2 sentences (+ 2 emojis), one question + the comment line.
               Plain text (no "**"); the social block is added when it is shared (brand layout)
  hashtags     the guide's core for the game + the clip's names / events; the 3 most important first
               (champion, game, event); 10-11 on YouTube (Instagram / TikTok take the first 3-5)
  tags         the guide's fixed tags + names / events of the clip, 12-14, at most 500 characters

Accuracy comes before style: a champion, an event (penta, quadra ...), a result (won / lost), a rank, "1v9", a
premade group or a friend's name is only written when the match data, the clip's words, the project name or the
creator's own note ("What happened in this match?") says so (unsupported()). The guide's examples show the rhythm
only: a text that shares a 4-word run with an example is written again (copies()). A title must name something
concrete of the clip (hollow()).
"""

from __future__ import annotations

import re
import unicodedata

from . import guide as guide_mod
from . import lexicon

TITLE_SCHEMA_KINDS = ("story", "fact", "reaction", "contrast", "question")
TITLE_SCHEMA = {"type": "object", "properties": {
    "titles": {"type": "array", "minItems": 4, "maxItems": 8, "items": {"type": "object", "properties": {
        "kind": {"type": "string", "enum": list(TITLE_SCHEMA_KINDS)}, "text": {"type": "string", "minLength": 8, "maxLength": 110}},
        "required": ["kind", "text"]}},
    "hook": {"type": "string", "minLength": 4, "maxLength": 60}},
    "required": ["titles", "hook"]}
LONG_DESC_SCHEMA = {"type": "object", "properties": {
    "intro": {"type": "string", "minLength": 20, "maxLength": 320},
    "story": {"type": "array", "minItems": 3, "maxItems": 4, "items": {"type": "string", "minLength": 15, "maxLength": 260}},
    "comment_topic": {"type": "string", "minLength": 8, "maxLength": 110}},
    "required": ["intro", "story", "comment_topic"]}
SHORT_DESC_SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string", "minLength": 20, "maxLength": 260},
    "question": {"type": "string", "minLength": 8, "maxLength": 110}},
    "required": ["summary", "question"]}

# ------------------------------------------------------------------ claims (what needs a source)

MULTI = [  # (level, pattern) in folded Turkish / English
    (5, r"\bpenta\w*|\bbeste bes\b|\b5\W?te 5\b|\bbes kisi\w*|\bbesini de\b|\bbesi de\b"),
    (4, r"\bquadra\w*|\bdortte dort\b|\b4\W?te 4\b|\bdort kisi\w*|\bdordunu de\b"),
    (3, r"\btriple\w*|\bucte uc\b|\b3\W?te 3\b|\buc kisi\w*|\buclu kill\b|\bucunu de\b"),
    (2, r"\bdouble\w*|\bikiside birden\b|\biki kisi\w*|\bikisini de\b"),
]
WIN = r"\bkazan(?:dik|dim|dilar|di|mak|ma|iyoruz)\b|\bgalibiyet\w*|\bzafer\w*|\bwin\b|\bwon\b|\bvictory\b|\bbeles lp\b"
LOSS = (r"\bkaybet(?:tik|tim|tiler|ti)\b|\bkaybedil\w*|\byenilgi\w*|\bmaci verdi\w*|\bmagl\w+|\bdefeat\b|\blost\b"
        r"|\bkaybettiginiz\b|\bkaybetmek\b")
ELO = r"\b(?:demir|bronz|gumus|platin|zumrut|elmas|master|grandmaster|challenger|iron|bronze|silver|platinum|diamond)\b"
VS = r"\b1v\d\b|\b1 ?e ?\d\b"
PRE = r"\b\d\W?l[iu] pre\b|\buclu pre\b|\bikili pre\b|\bpremade\b"
EVENT_LEVEL = {"lol_pentakill": 5, "lol_quadrakill": 4, "lol_triplekill": 3, "lol_doublekill": 2}


# typos a creator's guide may carry (fixed only in texts written in the guide, never for anybody else)
GUIDE_TYPOS = {"arkanaya yaslan": "arkana yaslan", "arkanaya yaslandım": "arkama yaslandım", "ejdera": "ejderha", "şut down": "shutdown"}


def proof_tr(text: str) -> tuple[str, list]:
    """style.proofread_tr + the guide's own typo list."""
    from . import style

    out, fixes = style.proofread_tr(text)
    for bad, good in sorted(GUIDE_TYPOS.items(), key=lambda x: -len(x[0])):
        new = re.sub(rf"\b{re.escape(bad)}" + ("" if bad == "ejdera" else r"\b"), good, out, flags=re.I)
        if new != out:
            fixes.append((bad, good))
            out = new
    return out, fixes


def clean_q(q: str, lang: str) -> str:
    """question.clean, and "seç.?" -> "seç?" (a dot before the question mark)."""
    from .. import question as qmod

    return qmod.clean(re.sub(r"[.。…]+(?=\s*[?？؟!]*\s*$)", "", str(q or "")), lang)


def fold(text: str) -> str:
    t = str(text or "").replace("İ", "i").replace("I", "ı").lower().replace("’", "'")
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch))
    return t.replace("ı", "i")


def levels(text: str) -> set[int]:
    low = fold(text)
    return {lv for lv, rx in MULTI if re.search(rx, low)}


def result_of(text: str) -> set[str]:
    low = fold(text)
    return ({"win"} if re.search(WIN, low) else set()) | ({"loss"} if re.search(LOSS, low) else set())


def data_levels(facts: dict) -> set[int]:
    out = set()
    for e in (facts or {}).get("events") or []:
        k = str(e.get("key") or "")
        if k in EVENT_LEVEL:
            out.add(EVENT_LEVEL[k])
    return out


def data_result(facts: dict) -> set[str]:
    keys = {str(e.get("key") or "") for e in (facts or {}).get("events") or []}
    return ({"win"} if "lol_victory" in keys else set()) | ({"loss"} if "lol_defeat" in keys else set())


def story_conflicts(story: str, facts: dict) -> list[dict]:
    """The creator's note vs the match data: [{kind, story, data}] (each asks the creator one short question)."""
    if not story or not story.strip():
        return []
    out = []
    sl, dl = levels(story), data_levels(facts)
    if sl and dl and not (sl & dl):
        name = {5: "penta", 4: "quadra", 3: "triple", 2: "double"}
        out.append({"kind": "multikill", "story": name[max(sl)], "data": name[max(dl)]})
    sr, dr = result_of(story), data_result(facts)
    if sr and dr and not (sr & dr):
        out.append({"kind": "result", "story": sorted(sr)[0], "data": sorted(dr)[0]})
    return out


def sources(*, facts: dict | None, clip_text: str = "", project_title: str = "", story: str = "",
            names=(), people=(), whole_match: bool = False) -> dict:
    """Everything a text may rely on. A kind the creator's note contradicts (match data says otherwise) is blocked:
    neither side is written (never made up). The note is about the whole match: it backs a claim of the long video
    (whole_match), never a claim of one clip that the clip's own data and words don't make."""
    conflicts = story_conflicts(story, facts or {})
    blocked = {c["kind"] for c in conflicts}
    text_no_story = " ".join([clip_text or "", project_title or ""])
    text = " ".join([text_no_story, story or ""]) if whole_match else text_no_story
    return {"facts": facts or {}, "text": fold(text), "text_no_story": fold(text_no_story), "story": story or "",
            "names": {fold(n) for n in names if n}, "people": [p for p in people or () if p], "blocked": blocked,
            "conflicts": conflicts}


def unsupported(text: str, src: dict) -> list[str]:
    """Claims of `text` that no source backs ([] = all fine)."""
    low = fold(text)
    errs = []
    facts = src.get("facts") or {}
    lv = levels(text)
    if lv:
        if "multikill" in src["blocked"]:
            errs.append("no kill count: the note and the match data disagree")
        else:
            have = data_levels(facts) | levels(src["text"])
            if not lv <= have:
                errs.append("a kill count (penta / quadra / triple) the clip does not show: leave it out")
    res = result_of(text)
    if res:
        if "result" in src["blocked"]:
            errs.append("no result: the note and the match data disagree")
        elif not res <= (data_result(facts) | result_of(src["text"])):
            errs.append("a result (won / lost) nobody said: leave it out")
    for m in re.finditer(ELO, low):
        if not re.search(rf"\b{re.escape(m.group(0))}\b", src["text"]):
            errs.append(f"the rank '{m.group(0)}' is not in the clip: leave it out")
            break
    for m in re.finditer(VS, low):
        keys = {fold(str(e.get("key") or "")) for e in facts.get("events") or []}
        if m.group(0).replace(" ", "") not in keys and m.group(0) not in src["text"]:
            errs.append(f"'{m.group(0)}' is not in the clip: leave it out")
            break
    if re.search(PRE, low) and not re.search(PRE, src["text"]):
        errs.append("a premade group nobody mentioned: leave it out")
    for p in src.get("people") or []:
        fp = fold(p)
        if re.search(rf"\b{re.escape(fp)}", low) and not re.search(rf"\b{re.escape(fp)}", src["text"]):
            errs.append(f"the name {p} is not in this clip: leave it out")
    return errs


def champions_in(text: str, gid: str | None) -> list[str]:
    from . import banks
    from .mytemplate import NAME_KINDS

    if not gid or gid not in banks.ids():
        return []
    low = fold(text)
    out = []
    for term, kind in banks.all_terms(banks.get(gid)):
        if kind in NAME_KINDS and len(term) >= 3 and re.search(rf"(?<!\w){re.escape(fold(term))}(?!\w)", low):
            out.append(term)
    return out


def unknown_champions(text: str, gid: str | None, src: dict) -> list[str]:
    return [c for c in champions_in(text, gid) if fold(c) not in src["names"] and fold(c) not in src["text"]]


# ------------------------------------------------------------------ copies / hollow / banned

STOP = set("ve ile ama bu bir da de mi mı ki çok en daha ne nasıl için gibi kadar yine sonra şimdi her hiç ben biz "
           "sen siz o onlar beni bizi bana bize benim bizim the a an and of to in on with is it".split())


def _shingles(text: str, n: int) -> set[tuple[str, ...]]:
    from . import style

    w = re.findall(r"[^\W_]+", fold(style.strip_emojis(re.sub(r"\([^()]*\)\s*$", "", text or ""))))
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def example_texts(g: dict, kind: str = "titles") -> list[str]:
    out: list[str] = []
    for e in g.get("examples") or []:
        if kind == "titles":
            out += list(e.get("titles") or []) + ([e["hook"]] if e.get("hook") else [])
        else:
            out += [e.get("description") or "", e.get("cta") or ""]
    if kind == "titles":
        out += list(g.get("short_titles") or []) + list(g.get("hooks") or [])
    else:
        out += list(g.get("ctas") or [])
    return [x for x in out if x]


def copies(text: str, g: dict, kind: str = "titles", n: int | None = None) -> str | None:
    """The example `text` copies (shares an n-word run with: 4 for titles, 5 for descriptions), else None."""
    n = n or (4 if kind == "titles" else 5)
    mine = _shingles(text, n)
    if not mine:
        return None
    for ex in example_texts(g, kind):
        if mine & _shingles(ex, n):
            return ex
    return None


def banned(text: str) -> str | None:
    low = fold(text)
    for w in guide_mod.BANNED:
        if re.search(rf"\b{re.escape(fold(w))}", low):
            return w
    return None


def anchors(*, facts: dict | None, names=(), story: str = "", what: str = "", quotes=()) -> set[str]:
    """Stems of the concrete things of a clip (names, events, the note's words, what happens)."""
    out: set[str] = set()

    def add(text: str, min_len: int = 4) -> None:
        for w in re.findall(r"[^\W\d_]+|\d+v\d+", fold(text)):
            if (len(w) >= min_len or re.fullmatch(r"\d+v\d+", w)) and w not in STOP:
                out.add(w[:5])

    for n in names or ():
        add(n, 3)
    for e in (facts or {}).get("events") or []:
        add(" ".join(str(e.get(k) or "") for k in ("word", "label", "search")), 3)  # "ace" is an event too
    for t in (facts or {}).get("terms") or []:
        add(str(t.get("term") if isinstance(t, dict) else t), 3)
    add(story or "")
    add(what or "", 5)
    for q in quotes or ():
        add(q)
    return out


HYPE_WORDS = {"efsan", "inani", "muhte", "harik", "mukem", "cilgi", "acayi", "olay", "tarih", "kaos", "sok", "katli",
              "yikim", "kabus", "ders", "rezal", "bozuk"}


# 1.2.123: the stock lines of the safe titles that name no event ("LISSANDRA İLE MAÇTAN BİR AN!"): hollow in guide mode
FILLERS = ("mactan bir an", "macin ortasinda", "yayindan bir an", "yayindan kisa bir an", "kaosun ortasinda",
           "macin en hareketli ani", "bu ani kliplemem", "a moment from the match", "in the middle of the match")


def filler(text: str) -> bool:
    t = " ".join(re.findall(r"[^\W\d_]+", fold(text)))
    # a line that ends in " an" / " ani" must end there ("MAÇTAN BİR ANDA ÇIKTIM" is fine); the others take endings
    return any(re.search(rf"\b{f}\b" if f.endswith((" an", " ani")) else rf"\b{f}", t) for f in FILLERS)


def hollow(text: str, anc: set[str], names=()) -> bool:
    """True = the title says nothing concrete about the clip (only hype words like EFSANE, or a stock line).
    names: a champion / player name alone is not concrete ("LISSANDRA İLE ŞOV ZAMANI!")."""
    if filler(text):
        return True
    skip = {fold(n)[:5] for n in names or () if n}
    words = [w[:5] for w in re.findall(r"[^\W\d_]+|\d+v\d+", fold(text)) if w not in STOP and len(w) >= 3]
    return not any(w in anc for w in words if w not in HYPE_WORDS and w not in skip)


# ------------------------------------------------------------------ form (code, never the AI)

LABEL_END = re.compile(r"\s*\(([^()]{2,40})\)\s*$")


def _emojis(facts: dict | None, moment: str | None, n: int, k: int = 0) -> str:
    from . import quality, style

    pair = style.emojis(quality.emojis_for(facts or {}, moment, k))
    extra = [e for e in style.emojis("🔥😱💀") if e not in pair]
    return "".join((pair + extra)[:max(0, n)])


def _core(text: str) -> str:
    from . import style

    t = re.sub(r"(?<![\w#])#[^\s#]+", " ", str(text or ""))
    t = LABEL_END.sub("", t)
    t = style.strip_emojis(t).replace("**", "").replace("__", "")
    return " ".join(t.split()).strip(" -–—,;:")


def label_for(g: dict, gid: str | None, slot: int) -> str:
    labs = (g.get("labels") or {}).get(gid or "") or []
    if not labs:
        return ""
    return labs[0] if slot == 0 or len(labs) == 1 else labs[1]


def label_slots(g: dict) -> tuple[int, ...]:
    n = g["rules"]["long_titles"]
    return (0, n - 1) if n >= 2 else (0,)


def emoji_count(g: dict, fmt: str) -> tuple[int, int]:
    r = g["rules"]
    if fmt == "long":
        return r["long_emojis"], r["long_emojis"]
    lo, hi = r["short_emojis"]
    return lo, hi


def finish(core: str, g: dict, fmt: str, *, lang: str, moment: str | None, facts: dict | None, names: set[str],
           k: int = 0, n_emoji: int | None = None) -> str:
    """A title core -> the guide's form (no label; see with_label)."""
    from . import style

    lo, hi = emoji_count(g, fmt)
    n = hi if n_emoji is None else max(lo, min(hi, n_emoji))
    em = _emojis(facts, moment, n, k)
    text = f"{_core(core)} {em}".strip()
    out = style.fix_title(text, lang, moment, names=None, rules={"case": "upper", "emoji_lo": n, "emoji_hi": n,
                                                                  "punct": True})
    out = names_ascii(out, names, lang)
    if fmt == "short":
        out = hook_break(out, g["rules"]["short_hook"])
    return out


def names_ascii(text: str, names: set[str], lang: str) -> str:
    """Champion / agent names keep their own letters in capitals (VIKTOR, never VİKTOR); Turkish words stay Turkish."""
    for n in sorted(names or (), key=len, reverse=True):
        if not n or not n.isascii():
            continue
        tr = "".join(lexicon.upper_char(ch, lang) for ch in n.lower())
        if tr != n.upper():
            text = re.sub(rf"(?<![^\W\d_]){re.escape(tr)}(?![^\W\d_])", n.upper(), text)
    return text


def hook_break(title: str, limit: int) -> str:
    """A Shorts title whose first part runs past `limit`: a pause ("..." / "!") where the sentence turns
    ("..., AMA ..." / ", ..."), so the hook ends within the first `limit` characters. Unchanged when there is none."""
    from . import style

    if style.hook_end(title) <= limit:
        return title
    best = None
    for m in re.finditer(r",\s+|\s+(?=(?:AMA|FAKAT|VE|SONRA|AMA YİNE|BUT|AND|THEN)\s)", title):
        if 8 <= m.start() <= limit - 3:
            best = m
    if best is None:
        return title
    if title[best.start()] == ",":
        return title[:best.start()] + "!" + " " + title[best.end():]
    return title[:best.start()] + "..." + title[best.start():]


def with_label(title: str, label: str) -> str:
    return f"{title} {label}".strip() if label else title


def fit_short(title: str, g: dict, *, lang: str, moment: str | None, facts: dict | None, names: set[str], k: int = 0) -> str:
    """A Shorts title over 100 characters: one emoji less, then cut after a whole word (never inside one)."""
    from . import style

    if len(title) <= guide_mod.TITLE_LIMIT:
        return title
    lo, _hi = emoji_count(g, "short")
    t = finish(title, g, "short", lang=lang, moment=moment, facts=facts, names=names, k=k, n_emoji=lo)
    if len(t) <= guide_mod.TITLE_LIMIT:
        return t
    body = style.split_title(t)[0]
    em = "".join(style.emojis(t))
    room = guide_mod.TITLE_LIMIT - len(em) - 2
    cut = body[:room].rsplit(" ", 1)[0].rstrip(" ,;:")
    if not cut.endswith(("!", "?", "...")):
        cut += "!"
    return f"{cut} {em}".strip()


def format_problems(title: str, g: dict, fmt: str, slot: int = 1, gid: str | None = None) -> list[str]:
    """The code check of one finished title ([] = it follows the guide's form)."""
    from . import style

    errs = []
    if "**" in title or "__" in title:
        errs.append("markdown")
    if re.search(r"(?<![\w#])#[^\s#]+", title):
        errs.append("hashtag in the title")
    if len(title) > guide_mod.TITLE_LIMIT:
        errs.append("over 100 characters")
    m = LABEL_END.search(title)
    body = LABEL_END.sub("", title) if m else title
    letters = [ch for ch in style.strip_emojis(body) if ch.isalpha()]
    if any(ch.islower() for ch in letters if ch != "v"):
        errs.append("not all capitals")
    if re.search(r"[a-zçğöşü]", style.strip_emojis(body).replace("v", "")):
        errs.append("lowercase letter")
    em = style.emojis(title)
    lo, hi = emoji_count(g, fmt)
    if not lo <= len(em) <= hi:
        errs.append(f"emoji count {len(em)} not {lo}-{hi}")
    if fmt == "long":
        lab = label_for(g, gid, slot)
        want = slot in label_slots(g) and bool(lab)
        if want and not (m and f"({m.group(1)})" == lab):
            errs.append(f"slot {slot + 1}: the game label is missing")
        if not want and m and guide_mod.text_game(m.group(1)):
            errs.append(f"slot {slot + 1}: a game label where the guide has none")
        lo_l, hi_l = g["rules"]["long_len"]
        if not lo_l <= len(title) <= hi_l:
            errs.append(f"length {len(title)} not {lo_l}-{hi_l}")
    else:
        if style.hook_end(title) > g["rules"]["short_hook"]:
            errs.append(f"hook ends after {g['rules']['short_hook']} characters")
    if not re.search(r"[!?…]|\.\.\.", style.strip_emojis(body)):
        errs.append('no "!" / "?"')
    return errs


def hook_problems(hook: str, g: dict) -> list[str]:
    from . import style

    errs = []
    lo, hi = g["rules"]["hook_words"]
    words = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", style.strip_emojis(hook))
    if not lo <= len(words) <= hi:
        errs.append(f"{len(words)} words, not {lo}-{hi}")
    if len(style.emojis(hook)) != 1:
        errs.append("not exactly 1 emoji")
    if any(ch.islower() for ch in style.strip_emojis(hook) if ch.isalpha() and ch != "v"):
        errs.append("not all capitals")
    last = fold(words[-1]) if words else ""
    if words and (last in DANGLING or (re.search(r"(?:dan|den|tan|ten)$", last) and last not in ADVERBS_DEN)
                  or filler(hook)):
        errs.append("cut off: the hook has to be a whole thought")
    return errs


ADVERBS_DEN = {"zaten", "birden", "yeniden", "gercekten", "simdiden", "aniden", "hemen", "sonradan", "onceden", "baştan",
               "bastan", "hidden", "titan", "golden", "garden", "sudden", "kendiliginden", "derinden", "candan"}
DANGLING = {"ama", "ile", "ve", "ki", "de", "da", "bir", "cok", "en", "gibi", "icin", "hem", "ya da", "veya", "the", "and",
            "but", "with", "a", "of"}


def finish_hook(text: str, *, lang: str, moment: str | None, facts: dict | None, names: set[str], k: int = 0,
                g: dict | None = None) -> str:
    from . import style

    lo, hi = (g or {}).get("rules", {}).get("hook_words", [3, 5])
    core = re.sub(r"[!?.…,;:]+$", "", _core(text)).strip()
    words = core.split()
    if len(words) > hi:
        return ""
    if len(words) < lo:
        return ""
    if lang == "tr":
        core, _f = proof_tr(core)
    up = names_ascii(style.upper(core, lang, None, None), names, lang)
    em = _emojis(facts, moment, 1, k)
    return f"{up} {em}".strip()


# ------------------------------------------------------------------ prompts

def pick_examples(g: dict, fmt: str, gid: str | None, n: int = 3) -> list[dict]:
    ex = list(g.get("examples") or [])
    order = [e for e in ex if e["format"] == fmt and e["game"] == (gid or "")]
    order += [e for e in ex if e["format"] == fmt and e not in order]
    order += [e for e in ex if e["game"] == (gid or "") and e not in order]
    order += [e for e in ex if e not in order]
    return order[:n]


def example_title_lines(g: dict, fmt: str, gid: str | None, n: int = 3) -> list[str]:
    lines: list[str] = []
    for e in pick_examples(g, fmt, gid, n):
        for t in e["titles"][:2]:
            lines.append(_core(t))
    if fmt == "short":
        lines += [_core(t) for t in g.get("short_titles") or []][:2]
    return [x for x in dict.fromkeys(lines) if x][:6]


def happened(fmt: str, what: str, story: str) -> str:
    if not story:
        return f"What really happened: {what}"
    if fmt == "long":
        return f"What really happened (the creator's own note): {story}\nThe moments: {what}"
    return (f"What happens in THIS clip: {what}\nThe creator's note about the whole match (use it only where it "
            f"fits this clip): {story}")


def title_prompt(g: dict, *, fmt: str, gid: str | None, game_name: str, what: str, facts_text: str, story: str,
                 n: int, avoid: list[str], problems: list[str], hooks: list[str]) -> str:
    lo_l, hi_l = g["rules"]["long_len"]
    size = (f"each idea 8-13 words (about {lo_l - 15}-{hi_l - 18} letters): one strong claim, then a second short "
            "part that adds the detail ('X! Y' or 'X + Y')") if fmt == "long" else (
        "each idea 5-10 words; the strongest words in the first 35 letters")
    ex = "\n".join(f"- {x}" for x in example_title_lines(g, fmt, gid)) or "- (none)"
    hk = "\n".join(f"- {_core(h)}" for h in hooks[:4]) or "- (none)"
    av = "\n".join(f"- {a}" for a in avoid[-12:])
    pr = "\n".join(f"- {p}" for p in problems[-8:])
    return f"""TASK: write {n} different Turkish title ideas for this {'long YouTube video' if fmt == 'long' else 'YouTube Short'} \
in the creator's own voice (first person "I / we", energetic gamer talk), plus one on-screen hook.
Game: {game_name or 'unknown (never name a game)'}
{happened(fmt, what, story)}
Certain facts: {facts_text or 'none'}

Rules:
- Every idea tells THIS clip's real story and names something concrete from above (the champion, the event, what happened).
- Use only the facts above. Never write a win / loss, a kill count (penta, quadra, triple), a rank, "1v9", a premade group
  or a friend's name unless it is written above or in the clip's lines.
- Exaggerate the feeling, never the facts.
- {size}.
- Normal letters, no emojis, no hashtags, no game label in brackets: the app adds those.
- Ideas must differ from each other (a story, a fact, a reaction, a contrast like "X AMA Y").
- Never copy the rhythm examples below; they are another clip's titles and only show the tone.
- hook: 3-5 words, the core of the moment (it stays on screen for the first 2 seconds).

Rhythm examples (other clips, do not copy):
{ex}
Hook rhythm examples (do not copy):
{hk}
{('Already used, write different ones:' + chr(10) + av) if av else ''}
{('Problems of your last ideas, fix them:' + chr(10) + pr) if pr else ''}"""


def desc_prompt(g: dict, *, fmt: str, gid: str | None, game_name: str, what: str, facts_text: str, story: str,
                title: str, problems: list[str]) -> str:
    exs = [e for e in pick_examples(g, fmt, gid, 4) if e.get("description")][:2]
    ex = "\n\n".join(f"Example (another video, do not copy):\n{e['description'][:600]}" for e in exs)
    qs = "\n".join(f"- {q}" for q in (list(g.get("ctas") or []) + [e["cta"] for e in g.get("examples") or [] if e.get("cta")])[:4])
    pr = "\n".join(f"- {p}" for p in problems[-8:])
    if fmt == "long":
        task = """Write the description of this long YouTube video in Turkish, first person, lively:
- intro: 1-2 sentences that tell the match's main story; name the champions / roles that are in the facts.
- story: 3-4 sentences about the combos, the fights, the funny or tense moments that really happened (no closing phrase: the app adds it).
- comment_topic: what viewers should write in the comments, as an object phrase that fits the sentence
  "Videoyu beğenmeyi, kanala abone olmayı ve ___ yorumlarda paylaşmayı unutmayın!" (e.g. "sizin en absürt ikilinizi");
  it must be about THIS video."""
    else:
        task = """Write the description of this YouTube Short in Turkish, first person, lively:
- summary: 1-2 sentences that tell what happened in the clip.
- question: one short question to the viewers about THIS clip (ends with "?")."""
    return f"""TASK: {task}
Game: {game_name or 'unknown (never name a game)'}
Title: {title}
{happened(fmt, what, story)}
Certain facts: {facts_text or 'none'}
Rules: only facts from above or the clip's lines; never a win / loss, a kill count, a rank, "1v9", a premade group or a
friend's name nobody said; no emojis, no hashtags, no markdown (**), no "subscribe" line (the app adds it); never copy
the examples, write new sentences.
{ex}
{('Question rhythm examples (do not copy):' + chr(10) + qs) if qs else ''}
{('Problems of your last answer, fix them:' + chr(10) + pr) if pr else ''}"""


# ------------------------------------------------------------------ writers

def _names(glossary, facts: dict | None, champion: str | None, gid: str | None = None) -> set[str]:
    """The champion / agent names of this clip (they keep their own capital I: VIKTOR)."""
    from .mytemplate import NAME_KINDS

    terms = [t["term"] for t in (facts or {}).get("terms") or [] if isinstance(t, dict) and t.get("kind") in NAME_KINDS]
    if champion:
        terms.append(champion)
    if glossary is not None and gid:
        terms += [c for t in glossary.terms for c in champions_in(t, gid)]
    return {w for t in terms for w in re.findall(r"[^\W\d_]+", t) if w.isascii() and len(w) > 2}


def core_problems(core: str, g: dict, *, lang: str, src: dict, gid: str | None, anc: set[str], quality_allowed,
                  reliable, doubtful, forbidden) -> list[str]:
    """Content rules of one idea (before the form): sources, copies, hollow, banned, the 1.2.84 quality gate."""
    from . import natural, quality, style

    errs = unsupported(core, src)
    if (u := unknown_champions(core, gid, src)):
        errs.append(f"the name {u[0]} is not in this clip: leave it out")
    if (c := copies(core, g)):
        errs.append(f"copies a rhythm example ('{_core(c)[:40]}'): write your own words")
    if (b := banned(core)):
        errs.append(f"never the word '{b}'")
    if hollow(core, anc, names=src.get("names") or ()):
        errs.append("says nothing concrete: name the event / what happened / what was said (a name alone is not enough)")
    if (h := natural.hype(core, lang)):
        errs.append(f"no clickbait phrase like {h[0]!r}")
    if natural.asks_viewer(core, lang):
        errs.append("never ask the viewer in a title")
    if forbidden and (fx := forbidden(core)):
        errs.append(f"never name {fx}")
    if quality_allowed is not None:
        errs += [e for e in quality.problems(style.upper(core, lang), lang=lang, allowed=quality_allowed,
                                             reliable=reliable, doubtful=doubtful) if e not in errs]
    return errs


def my_champion(facts: dict | None, champion: str | None) -> str | None:
    """The player's own champion: the match data's ("game" term) wins over a guess from the project name
    ("liss panth kha" reads as Pantheon, the match data says Lissandra)."""
    from .mytemplate import NAME_KINDS

    for t in (facts or {}).get("terms") or []:
        if isinstance(t, dict) and t.get("src") == "game" and t.get("kind") in NAME_KINDS and t.get("term"):
            return str(t["term"])
    return champion


def clauses(text: str, minc: int = 2) -> list[str]:
    from . import style

    out = []
    for c in re.split(r"[!?.…,]+", fold(style.strip_emojis(LABEL_END.sub("", text)))):
        w = c.split()
        if len(w) > 2 and w[1] == "ile":  # "AHRI İLE İKİSİNİ BİRDEN İNDİRDİM" = "İKİSİNİ BİRDEN İNDİRDİM"
            w = w[2:]
        content = [x for x in w if x not in STOP and x[:5] not in HYPE_WORDS and x not in ("ya", "oha", "lan")]
        if w and len(content) >= minc:  # a clause of 2+ content words; never "BU NE YA"
            out.append(" ".join(w))
    return out


def same_clause(a: str, b: str) -> bool:
    """'LISSANDRA İLE İLK KANI ALDIM! İKİSİNİ BİRDEN İNDİRDİM!' and '... İKİSİNİ BİRDEN İNDİRDİM! ...' read as one."""
    ca, cb = set(clauses(a, 1)), set(clauses(b, 1))
    if ca and cb and (ca <= cb or cb <= ca):  # "ZAFER BİZİM!" inside "ZAFER BİZİM! BU SEFER TUTTU!"
        return True
    return bool(set(clauses(a)) & set(clauses(b)))


def same_start(a: str, b: str, n: int = 3) -> bool:
    """Two options that open with the same 3 words read as one ("MEZUN OLDUK DERKEN ... YAPTI / PATLADI")."""
    from . import style

    fa = re.findall(r"[^\W_]+", fold(style.strip_emojis(LABEL_END.sub("", a))))
    fb = re.findall(r"[^\W_]+", fold(style.strip_emojis(LABEL_END.sub("", b))))
    sa = fa[2:] if len(fa) > 2 and fa[1] == "ile" else fa  # "VIKTOR İLE PENTAKILL" / "VIKTOR İLE SHUTDOWN" differ
    sb = fb[2:] if len(fb) > 2 and fb[1] == "ile" else fb
    if min(len(sa), len(sb)) <= 4 and len(sa) > 2 and len(sb) > 2 and sa[:2] == sb[:2]:
        return True  # short ones: "TAKIM SAVAŞINA DALDIK!" / "TAKIM SAVAŞINA GİRDİK!"
    return len(fa) >= n and fa[:n] == fb[:n]


def assemble_titles(cores: list[dict], g: dict, fmt: str, *, lang: str, moment: str | None, facts: dict | None,
                    names: set[str], gid: str | None, k: int = 0) -> list[dict]:
    """Picks the guide's number of titles from the checked cores (best first) and gives each its form; long videos:
    the label slots take the cores that fit 55-85 characters WITH the label."""
    from . import options

    n = g["rules"]["long_titles"] if fmt == "long" else g["rules"]["short_titles"]
    finished = []
    for i, c in enumerate(cores):
        t = finish(c["core"], g, fmt, lang=lang, moment=moment, facts=facts, names=names, k=k + i)
        if fmt == "short":
            t = fit_short(t, g, lang=lang, moment=moment, facts=facts, names=names, k=k + i)
        finished.append({**c, "text": t})
    out: list[dict | None] = [None] * n
    used: list[str] = []

    def free(t: dict) -> bool:
        return t["text"] not in used and all(options.different(t["text"], u) and not same_start(t["text"], u)
                                             and not same_clause(t["text"], u) for u in used)

    if fmt == "long":
        lo, hi = g["rules"]["long_len"]
        # the label slots first (a label needs a shorter title), then the others in order
        order = [x for x in label_slots(g) if x < n] + [x for x in range(n) if x not in label_slots(g)]
        for slot in order:
            lab = label_for(g, gid, slot) if slot in label_slots(g) else ""
            for t in finished:
                full = with_label(t["text"], lab)
                if free(t) and lo <= len(full) <= hi and not format_problems(full, g, fmt, slot, gid):
                    out[slot] = {**t, "text": full}
                    used.append(t["text"])
                    break
    else:
        for slot in range(n):
            for t in finished:
                if free(t) and not format_problems(t["text"], g, fmt, slot, gid):
                    out[slot] = t
                    used.append(t["text"])
                    break
    return [t for t in out if t is not None]


def quote_cores(quotes, lang: str) -> list[str]:
    """1.2.123: what was really said in the clip as a title ('"KAÇ TANE GELİYOR YA!"'): concrete when no event is known."""
    out = []
    for q in quotes or ():
        q = re.sub(r"[\"“”«»]", "", " ".join(str(q).split())).strip(" .,;:")
        if not 3 <= len(q.split()) <= 7 or len(q) > 60 or broken_text(q) or banned(q) or re.search(r"\s['’]", q):
            continue
        end = "" if q[-1] in "!?" else "!"
        out.append(f"\"{q}{end}\"")
    return out


def safe_cores(g: dict, fmt: str, *, facts: dict | None, moment: str | None, lang: str, what: str, champion: str | None,
               used, src: dict, anc: set[str], gid: str | None, quotes=(), forbidden=None) -> list[str]:
    """Event titles (always correct) as cores; long videos join two of them into one 55-85 character title."""
    from . import quality

    cores = [c for c in quality.safe_titles(facts or {}, moment, lang, n=14, what=what, champion=champion,
                                            used=list(used or ())) if not unsupported(c, src) and not banned(c)
             and not unknown_champions(c, gid, src) and not filler(c)]
    cores = [_core(c) for c in cores if _core(c)]
    if champion:  # "BİR ANDA ÖLDÜM!" -> "SERAPHINE İLE BİR ANDA ÖLDÜM!" (a first-person line only), named ones first
        named = [c for c in cores if fold(champion) in fold(c)]
        with_name = [f"{champion} ile {c}" for c in cores if c not in named
                     and re.search(r"[dt][ıiuü]m\W*$", fold(c)) and lang == "tr"]
        cores = named + with_name + [c for c in cores if c not in named]
    names = [n for n in [champion, *(src.get("names") or ())] if n]
    ev_map = quality.EVENT_TITLES_TR if lang == "tr" else {}
    from_events = {fold(_core(t.replace("{c}", ""))).replace(" ile ", " ").strip()
                   for k in quality.event_keys(facts or {}) for t in ev_map.get(k, [])}

    def concrete(c: str) -> bool:  # an event's own title ("MAÇI KAZANDIK!" for a victory) or a concrete word
        return fold(c).replace(" ile ", " ").replace(fold(champion or "~"), "").strip() in from_events \
            or not hollow(c, anc, names)
    cores = [c for c in cores if concrete(c)] + [c for c in cores if not concrete(c)]
    if not quality.event_keys(facts or {}):  # the last resort: what was really said (never before an event title)
        cores += [c for c in quote_cores(quotes, lang) if not unsupported(c, src) and not unknown_champions(c, gid, src)
                  and not copies(c, g, n=3) and not (forbidden and forbidden(c))]
    if fmt != "long":
        return cores
    lo, hi = g["rules"]["long_len"]
    out = []
    for i, a in enumerate(cores):
        out.append(a)
        for b in cores[i + 1:]:
            if not set(fold(a).split()) & set(fold(b).split()):
                joined = f"{a.rstrip('!?.')}! {b}"
                if lo - 3 <= len(joined) + 3 <= hi:
                    out.append(joined)
    return out


def write_titles(model, g: dict, *, system: str, context: str, lang: str, fmt: str, gid: str | None, game_name: str,
                 what_happens: str, facts_text: str, facts: dict | None, clip_text: str, glossary, used_titles: list[str],
                 forbidden, moment: str | None, avoid: list[str] | None = None, champion: str | None = None,
                 reliable=None, doubtful=frozenset(), quality_allowed=None, story: str = "", project_title: str = "",
                 temperature: float = 0.8, k: int = 0) -> dict:
    """{titles: [{text, style, score?}] x guide count, hook, checks}."""
    from . import quality

    champion = my_champion(facts, champion)

    n_out = g["rules"]["long_titles"] if fmt == "long" else g["rules"]["short_titles"]
    names = _names(glossary, facts, champion, gid)
    all_names = set(names) | {champion or ""} | {t["term"] for t in (facts or {}).get("terms") or [] if isinstance(t, dict)}
    if glossary is not None:
        all_names |= set(glossary.terms)
    src = sources(facts=facts, clip_text=clip_text, project_title=project_title, story=story, whole_match=fmt == "long",
                  names=all_names, people=g.get("people") or [])
    anc = anchors(facts=facts, names=[x for x in all_names if x], story=story, what=what_happens,
                  quotes=reliable or ())
    hooks = list(g.get("hooks") or []) + [e["hook"] for e in g.get("examples") or [] if e.get("hook")]
    checks: dict = {"style": "guide", "rejected": [], "rounds": 0, "conflicts": src["conflicts"]}
    pool: list[dict] = []
    problems: list[str] = []
    hook_ideas: list[str] = []
    avoid = list(avoid or [])
    for _r in range(3):
        checks["rounds"] += 1
        prompt = context + "\n\n" + title_prompt(
            g, fmt=fmt, gid=gid, game_name=game_name, what=what_happens, facts_text=facts_text,
            story=story if "result" not in src["blocked"] and "multikill" not in src["blocked"] else "",
            n=6, avoid=used_titles[-12:] + avoid + [p["core"] for p in pool], problems=problems, hooks=hooks)
        try:
            d = model.json(system, prompt, TITLE_SCHEMA, temperature=temperature, num_predict=1200)
        except Exception as exc:  # noqa: BLE001 - safe titles fill up below
            checks.setdefault("errors", []).append(str(exc)[:160])
            break
        d.pop("_soft_errors", None)
        if d.get("hook"):
            hook_ideas.append(str(d["hook"]))
        start = len(pool)
        for t in d.get("titles") or []:
            raw = " ".join(str(t.get("text") or "").split())
            if not raw:
                continue
            core = _core(glossary.canonicalize(raw) if glossary is not None else raw)
            if lang == "tr":
                from . import style

                core, _f = proof_tr(core)
            errs = core_problems(core, g, lang=lang, src=src, gid=gid, anc=anc, quality_allowed=quality_allowed,
                                 reliable=reliable, doubtful=doubtful, forbidden=forbidden)
            if fmt == "long":
                lo, hi = g["rules"]["long_len"]
                if len(core) + 3 < lo - 15:
                    errs.append(f"too short for a long-video title: write 8-13 words (about {lo - 15}-{hi - 18} letters)")
                elif len(core) + 3 > hi:
                    errs.append(f"too long: at most {hi - 18} letters")
            elif len(core) > 95:
                errs.append("too long")
            if any(fold(core) == fold(p["core"]) for p in pool):
                errs.append("duplicate")
            if errs:
                checks["rejected"].append({"text": core, "reason": "; ".join(errs)})
                problems.append(f"'{core}': {'; '.join(errs)}")
                continue
            pool.append({"core": core, "style": t.get("kind") or "story"})
        fresh = pool[start:]
        if fresh:  # 1.2.84 editor: scored on the capitals form (the way the guide's titles read)
            from . import style

            for t, sc in zip(fresh, quality.score(model, [style.upper(p["core"], lang) for p in fresh], lang)):
                t["score"] = round(sc, 3)
                if sc < quality.SCORE_MIN:
                    pool.remove(t)
                    checks["rejected"].append({"text": t["core"], "reason": quality.JUDGE_PROBLEM, "score": t["score"]})
                    problems.append(f"'{t['core']}': {quality.JUDGE_PROBLEM}")
        pool.sort(key=lambda p: -float(p.get("score", 0)))
        titles = assemble_titles(pool, g, fmt, lang=lang, moment=moment, facts=facts, names=names, gid=gid, k=k)
        if len(titles) >= n_out:
            break
    titles = assemble_titles(pool, g, fmt, lang=lang, moment=moment, facts=facts, names=names, gid=gid, k=k)
    if len(titles) < n_out:  # what the AI could not write right becomes an event title
        safe = [{"core": c, "style": "safe"} for c in safe_cores(
            g, fmt, facts=facts, moment=moment, lang=lang, what=what_happens, champion=champion,
            used=used_titles + avoid, src=src, anc=anc, gid=gid, quotes=reliable or (), forbidden=forbidden)
            if not copies(c, g)]
        titles = assemble_titles(pool + safe, g, fmt, lang=lang, moment=moment, facts=facts, names=names, gid=gid, k=k)
        checks["safe"] = sum(t.get("style") == "safe" for t in titles)
    hook = ""
    hook_cands: list[str] = []
    checked = {fold(p["core"]) for p in pool}
    for h in hook_ideas + [p["core"] for p in pool]:
        if fold(h) not in checked:  # the AI's own hook idea: the same word / fact / spelling checks as a title
            hc = _core(glossary.canonicalize(h) if glossary is not None else h)
            if lang == "tr":
                from . import style

                hc, _f = proof_tr(hc)
            herrs = core_problems(hc, g, lang=lang, src=src, gid=gid, anc=anc, quality_allowed=quality_allowed,
                                  reliable=reliable, doubtful=doubtful, forbidden=forbidden)
            if herrs:
                checks["rejected"].append({"text": hc, "reason": "hook: " + "; ".join(herrs)})
                continue
            h = hc
        cand = finish_hook(h, lang=lang, moment=moment, facts=facts, names=names, k=k, g=g)
        if cand and not hook_problems(cand, g) and not unsupported(cand, src) and not banned(cand) \
                and not copies(cand, g, n=3) and not unknown_champions(cand, gid, src) and cand not in hook_cands:
            hook_cands.append(cand)
        if len(hook_cands) >= 4:
            break
    if hook_cands:  # 1.2.123: the editor reads the hooks too ("BARON GELECEK BÜYÜK" is no Turkish sentence)
        from . import style

        for cand, sc in zip(hook_cands, quality.score(model, [style.strip_emojis(c) for c in hook_cands], lang)):
            if sc >= quality.SCORE_MIN:
                hook = cand
                break
            checks["rejected"].append({"text": cand, "reason": "hook: " + quality.JUDGE_PROBLEM, "score": round(sc, 3)})
    if not hook:  # a whole clause of a title, else of an event title (never none when anything is known)
        more = [{"core": c} for c in safe_cores(g, "short", facts=facts, moment=moment, lang=lang, what=what_happens,
                                                 champion=champion, used=(), src=src, anc=anc, gid=gid,
                                                 quotes=reliable or (), forbidden=forbidden)]
        for t in [*titles, *more]:
            hook = shorten_hook(t.get("core") or t["text"], g, lang=lang, moment=moment, facts=facts, names=names, k=k)
            if hook:
                break
    out = [{"text": t["text"], "style": t.get("style") or "story", **({"score": t["score"]} if "score" in t else {}),
            "core": t.get("core") or ""} for t in titles]
    checks["hook"] = hook  # kept with the titles: "Change titles" never touches the burned-in hook (one clip = its own video)
    return {"titles": out, "hook": hook, "checks": checks}


def shorten_hook(core: str, g: dict, *, lang: str, moment: str | None, facts: dict | None, names: set[str],
                 k: int = 0) -> str:
    """The first clause of a title as the hook (3-5 words), cut only between words."""
    lo, hi = g["rules"]["hook_words"]
    core = re.sub(r"[\"“”«»]", "", core)
    for clause in re.split(r"[!?,.…+]", _core(core)):  # a whole clause only: a cut one reads broken
        part = clause.split()
        if lo <= len(part) <= hi:
            h = finish_hook(" ".join(part), lang=lang, moment=moment, facts=facts, names=names, k=k, g=g)
            if h and not hook_problems(h, g) and not copies(h, g, n=3):
                return h
    return ""


def restore_names(text: str, names) -> str:
    """'lıssandra' (a capitals title made lowercase the Turkish way) -> 'Lissandra'."""
    m = {fold(n): n for n in names or () if n and " " not in n}
    return re.sub(r"[^\W\d_]+", lambda x: m.get(fold(x.group(0)), x.group(0)), text) if m else text


def _sent(text: str) -> str:
    t = " ".join(str(text or "").replace("**", "").replace("__", "").split()).strip()
    t = re.sub(r"\b([Dd][ae])([A-ZÇĞİÖŞÜ][a-zçğıöşü])", r"\1 \2", t)  # "Siz deLeague" -> "Siz de League"
    if t and t[-1] not in ".!?…":
        t += "."
    return t


def _first_person(text: str, lang: str) -> bool:
    from . import style

    return style.person_problem(text, lang) is None


def desc_problems(parts: dict, fmt: str, g: dict, *, lang: str, src: dict, gid: str | None, forbidden,
                  quality_check) -> list[str]:
    from . import natural, style

    errs = []
    body_parts = [parts.get("intro") or "", *(parts.get("story") or [])] if fmt == "long" else [parts.get("summary") or ""]
    body = " ".join(body_parts)
    extra = parts.get("comment_topic") if fmt == "long" else parts.get("question")
    allt = f"{body} {extra or ''}"
    errs += unsupported(allt, src)
    if (bt := broken_text(allt)):
        errs.append(bt)
    if (u := unknown_champions(allt, gid, src)):
        errs.append(f"the name {u[0]} is not in this clip: leave it out")
    if (c := copies(allt, g, "description")):
        errs.append(f"copies the example ('{c[:50]}'): write new sentences")
    if (b := banned(allt)):
        errs.append(f"never the word '{b}'")
    if style.emojis(body) or "#" in allt:
        errs.append("no emojis or hashtags (the app adds them)")
    errs += [e for e in natural.problems(body, lang, "description") if "emoji" not in e]
    errs += style._common_desc_problems(body, lang, forbidden)
    if quality_check is not None and body:
        errs += [e for e in quality_check(body) if e not in errs]
    if fmt == "long":
        if not 1 <= len(style._sentences(parts.get("intro") or "")) <= 2:
            errs.append("intro: 1-2 sentences")
        if not 3 <= len(parts.get("story") or []) <= 4:
            errs.append("story: 3-4 sentences")
        topic = " ".join(str(extra or "").split())
        if not topic or "?" in topic or len(topic) > 100 or not re.search(r"[ıiuü]$|[ıiuü]n[ıiuü]$|y[ıiuü]$", topic.lower()):
            errs.append("comment_topic: an object phrase that fits '... ve ___ yorumlarda paylaşmayı unutmayın' (ends like 'ikilinizi')")
    else:
        q = " ".join(str(extra or "").split())
        if not q.endswith("?"):
            errs.append("question: end it with '?'")
        elif (qbad := question_problem(q, lang, src)):
            errs.append(f"question: {qbad}")
        if not 1 <= len(style._sentences(parts.get("summary") or "")) <= 2:
            errs.append("summary: 1-2 sentences")
    if body and not _first_person(body, lang):
        errs.append("write in the first person (I / we)")
    return errs


# a word split by a dot ("yak. lanarak"): a short piece, a dot, then the sentence goes on in lower case
SPLIT_WORD = re.compile(r"(?<![\w.])([^\W\d_]{1,4})\. [a-zçğıöşü]")
ABBREV = {"vs", "vb", "vd", "bkz", "örn", "dk", "sn", "dr", "no", "sa", "bs", "etc", "eg", "ie", "mr", "mrs", "st"}


def broken_text(text: str) -> str:
    """1.2.123: text that leaked from the model's answer format ("comment_topic_suggestion_1", "_pantheon_") or a word
    split in two: never published. '' = fine."""
    if "_" in text or re.search(r"\b[a-z]+[A-Z][a-z]+[A-Z]", text):
        return "a code word leaked into the text (with _ ): write plain sentences only"
    loose = re.sub(r"(?<=[\w\"”»’'])['’](?=\w)", "", text)  # "Ace'i", "“Baron”'u": a suffix, not a quote
    if loose.count("'") % 2 or loose.count("‘") != loose.count("’"):
        return "a quote mark is left open: write whole sentences"
    for m in SPLIT_WORD.finditer(text):
        if m.group(1).lower() not in ABBREV:
            return f"a word is split by a dot ('{m.group(0)}'): write whole words"
    return ""


# "yaşadı mıdınız" (for "yaşadınız mı"): a past verb, then the question word with the person ending
WRONG_MI_TR = re.compile(r"\w+[dt][ıiuü] m[ıiuü]d[ıiuü](?:n[ıiuü]z|n|m|k)?\b(?<!m[ıiuü]d[ıiuü]r)|\w+m[ıiuü]şt[ıiuü] m[ıiuü]\b",
                         re.I)  # + "etmişti mi"


def ascii_back(text: str) -> str:
    """'pentakıll' (an English game word lowered the Turkish way) -> 'pentakill'; real Turkish words stay."""
    from . import lexicon

    def fix(m: re.Match) -> str:
        w = m.group(0)
        if "ı" not in w or lexicon.zipf(w.lower(), "tr") > 0:
            return w
        alt = w.replace("ı", "i")
        return alt if lexicon.zipf(alt.lower(), "en") > 1 or lexicon.zipf(alt.lower(), "tr") > 0 else w

    return re.sub(r"[^\W\d_]+", fix, text)


def question_problem(q: str, lang: str, src: dict) -> str | None:
    """The Short description's one question: the end-question rules (one question, no stock phrase, Turkish grammar)
    and about THIS clip (it names something that happens in it)."""
    from .. import question as qmod

    bad = qmod.problem(clean_q(q, lang), lang, set(), guided=True)
    if bad is None and lang == "tr" and (not qmod._harmony_ok(q) or qmod._ODD_TR.search(q) or WRONG_MI_TR.search(q)):
        bad = "wrong grammar"
    if bad is None and hollow(q, anchors(facts=src["facts"], names=src["names"], what=src["text"])):
        bad = "name the one thing that happens in this clip"
    return bad


def assemble_description(parts: dict, fmt: str, g: dict, *, facts: dict | None, moment: str | None, k: int = 0) -> str:
    """The description body in the guide's layout (the social block and hashtags are added when it is shared)."""
    em = _emojis(facts, moment, 2, k)
    if fmt == "long":
        intro = " ".join(_sent(s) for s in [parts.get("intro") or ""])
        story = " ".join(_sent(s) for s in parts.get("story") or [] if str(s).strip())
        sign = g.get("sign_off") or ""
        if sign and fold(sign) not in fold(story):
            story = f"{story} {sign}".strip()
        topic = " ".join(str(parts.get("comment_topic") or "").split()).rstrip(".!?")
        cta = (g.get("cta_long") or "").replace("{question}", topic) if g.get("cta_long") and topic else ""
        return "\n\n".join(x for x in (f"{intro} {em}".strip(), story, cta) if x)
    summary = " ".join(_sent(s) for s in [parts.get("summary") or ""])
    q = " ".join(str(parts.get("question") or "").split())
    line = f"{q} {g.get('shorts_comment') or ''}".strip()
    return "\n\n".join(x for x in (f"{summary} {em}".strip(), line) if x)


FALLBACK = {
    "tr": {"story": "Maçın bu anını baştan sona bu videoda izleyebilirsiniz.",
           "topic": "bu maç hakkındaki düşüncelerinizi", "question": "Siz olsanız burada ne yapardınız?"},
    "en": {"story": "You can watch this moment of the match from start to finish in this video.",
           "topic": "your thoughts on this match", "question": "What would you have done here?"},
}


def fact_story(facts: dict | None, champion: str | None, lang: str, fb: dict) -> list[str]:
    """1.2.123: the long video's story when the AI's sentences failed: only what the match data says, never a guess."""
    from . import longtext, quality

    if lang != "tr":
        return [fb["story"]]
    keys = [k for k in dict.fromkeys(str(e.get("key") or "") for e in longtext.ranked((facts or {}).get("events") or []))
            if k in quality.EVENT_SENTENCE_TR]
    lines = ([f"Bu maçta {champion} oynadım."] if champion else []) + [quality.EVENT_SENTENCE_TR[k] for k in keys]
    lines = list(dict.fromkeys(lines))[:3]
    return lines + [fb["story"]]


def fact_topic(champion: str | None, lang: str, fb: dict) -> str:
    return f"bu maçtaki en sevdiğiniz {champion} anını" if champion and lang == "tr" else fb["topic"]


DESC_SCORE_MIN = 0.18  # measured on real clips: broken sentences 0.09-0.17, plain correct ones 0.16-0.38


def question_score_text(q: str) -> str:
    """The editor was tuned on titles and dislikes the creator's "Sence ..." opening: it reads the rest."""
    return re.sub(r"^\s*sence\s+", "", q, flags=re.I) or q


def editor_problems(model, d: dict, fmt: str, lang: str) -> list[str]:
    """Each sentence of the description (and the Short's question) through the Turkish editor. Long videos: a weak
    story sentence is dropped while 2 good ones are left."""
    from .. import question as qmod
    from . import quality

    if fmt == "long":
        story = [str(x) for x in d.get("story") or [] if str(x).strip()]
        texts = [str(d.get("intro") or "")] + story
        sc = quality.score(model, texts, lang)
        if sc[0] < DESC_SCORE_MIN:
            return ["intro: the editor found it unnatural: one simple, correct sentence"]
        keep = [x for x, v in zip(story, sc[1:]) if v >= DESC_SCORE_MIN]
        if len(keep) < 2:
            return ["story: the editor found these sentences unnatural: short, simple, correct sentences"]
        d["story"] = keep
        return []
    summary, q = str(d.get("summary") or ""), str(d.get("question") or "")
    sc = quality.score(model, [summary, question_score_text(q)], lang)
    errs = []
    if sc[0] < DESC_SCORE_MIN:
        errs.append("summary: the editor found it unnatural: one simple, correct sentence about what happens")
    if sc[1] < qmod.SCORE_MIN:
        errs.append("question: say it the way people really talk, simple and correct Turkish")
    return errs


def fallback_question(lang: str, champion: str | None, fb: dict) -> str:
    """A plain question that still names this clip's champion when there is one."""
    if champion and lang == "tr":
        return f"Siz {champion} ile burada ne yapardınız?"
    if champion and lang == "en":
        return f"What would you have done here as {champion}?"
    return fb["question"]


def write_description(model, g: dict, *, system: str, context: str, lang: str, fmt: str, gid: str | None,
                      game_name: str, what_happens: str, facts_text: str, facts: dict | None, clip_text: str, title: str,
                      glossary, forbidden, quality_check=None, story: str = "", project_title: str = "",
                      champion: str | None = None, moment: str | None = None, k: int = 0,
                      champion_certain: bool = False) -> dict:
    """{text, problems, mood_hashtags, search_tags}: body only (no hashtags / socials).
    champion_certain: the champion comes from the match data (the long fallback may then say it)."""
    champion = my_champion(facts, champion)
    all_names = {champion or ""} | {t["term"] for t in (facts or {}).get("terms") or [] if isinstance(t, dict)}
    if glossary is not None:
        all_names |= set(glossary.terms)
    src = sources(facts=facts, clip_text=clip_text, project_title=project_title, story=story, whole_match=fmt == "long",
                  names=all_names, people=g.get("people") or [])
    schema = LONG_DESC_SCHEMA if fmt == "long" else SHORT_DESC_SCHEMA
    problems: list[str] = []
    best = None
    for r in range(3):
        prompt = context + "\n\n" + desc_prompt(g, fmt=fmt, gid=gid, game_name=game_name, what=what_happens,
                                                facts_text=facts_text, story=story if not src["blocked"] else "",
                                                title=_core(title), problems=problems)
        try:
            d = model.json(system, prompt, schema, temperature=0.6 + 0.1 * r, num_predict=1400 if fmt == "long" else 700)
        except Exception as exc:  # noqa: BLE001 - the fallback text below
            problems = [str(exc)[:160]]
            break
        d.pop("_soft_errors", None)
        if lang == "tr":
            for key in ("intro", "summary", "comment_topic", "question"):
                if d.get(key):
                    d[key], _f = proof_tr(" ".join(str(d[key]).split()))
            if d.get("question"):
                from .. import question as qmod

                d["question"] = clean_q(qmod.fix_tr(d["question"]), lang)
            if d.get("story"):
                d["story"] = [proof_tr(" ".join(str(s).split()))[0] for s in d["story"]]
        errs = desc_problems(d, fmt, g, lang=lang, src=src, gid=gid, forbidden=forbidden, quality_check=quality_check)
        if not errs and lang == "tr":  # the editor hears broken Turkish the rules miss
            errs = editor_problems(model, d, fmt, lang)
        cand = {"parts": d, "problems": errs}
        if best is None or len(errs) < len(best["problems"]):
            best = cand
        if not errs:
            break
        problems = errs
    fb = FALLBACK.get(lang) or FALLBACK["en"]
    if best is None or best["problems"]:
        parts = dict((best or {}).get("parts") or {})
        hard = [e for e in (best or {}).get("problems") or []
                if not e.startswith(("intro:", "story:", "summary:", "comment_topic", "question:", "write in the first"))
                or ("the editor" in e and not e.startswith("question"))]  # broken Turkish is never kept
        if best is None or hard:  # never a made-up fact: the plain fallback built from the title
            core = _core(title)
            intro = ascii_back(restore_names(lexicon.sentence_case(core, lang) if core else "", all_names))
            intro = intro.rstrip("!?.") + "!"
            q_ok = best is not None and str(parts.get("question") or "").strip().endswith("?") and not any(
                e.startswith("question") for e in best["problems"])
            parts = {"intro": intro, "story": fact_story(facts, champion if champion_certain else None, lang, fb), "summary": intro,
                     "comment_topic": fact_topic(champion, lang, fb),
                     "question": parts["question"] if q_ok else fallback_question(lang, champion, fb)}
        else:  # only the layout was off: keep the words, fix the layout
            if fmt == "long":
                parts.setdefault("story", fact_story(facts, champion if champion_certain else None, lang, fb))
                topic = " ".join(str(parts.get("comment_topic") or "").split())
                if not topic or "?" in topic or len(topic) > 100:
                    parts["comment_topic"] = fact_topic(champion, lang, fb)
            elif any(e.startswith("question") for e in (best or {}).get("problems") or []) or \
                    not str(parts.get("question") or "").strip().endswith("?"):
                parts["question"] = fallback_question(lang, champion, fb)
        best = {"parts": parts, "problems": (best or {}).get("problems") or [], "fallback": True}
    text = assemble_description(best["parts"], fmt, g, facts=facts, moment=moment, k=k)
    q = " ".join(str(best["parts"].get("question") or "").split()) if fmt != "long" else ""
    q_fb = bool(q) and q in {fallback_question(lang, champion, fb), fb["question"]}
    return {"text": text, "problems": best["problems"], "mood_hashtags": [], "search_tags": [],
            "conflicts": src["conflicts"], "question": q, "question_fallback": q_fb,
            **({"fallback": True} if best.get("fallback") else {})}


# ------------------------------------------------------------------ hashtags + tags (code only)

def hashtags(g: dict, *, fmt: str, gid: str | None, game_name: str, facts: dict | None, champion: str | None,
             moment: str | None, forbidden=None) -> list[str]:
    """The guide's hashtags for one clip / video: champion, game, event first; 10-11 (the guide's range)."""
    from .. import analyze
    from . import platformtext, style

    champion = my_champion(facts, champion)

    lo, hi = g["rules"]["hashtags"]
    gt = style.game_tags(gid, game_name) if gid else {}
    core = list((g.get("hashtag_cores") or {}).get(gid or "") or [])
    if not core and gt:
        core = [x for x in (gt.get("tag"), gt.get("tr")) if x]
    if g.get("channel_tag") and g["channel_tag"].casefold() not in {c.casefold() for c in core}:
        core.append(g["channel_tag"])
    game_tag = next((t for t in core if guide_mod.tag_game(t) == gid), core[0] if core else "")
    names = []
    own = None
    for t in (facts or {}).get("terms") or []:
        if isinstance(t, dict) and t.get("src") == "game":
            own = own or t["term"]
    for n in [own, champion] + [t["term"] for t in (facts or {}).get("terms") or []
                                if isinstance(t, dict) and t.get("kind") in ("champion", "champions", "agent", "operator",
                                                                               "character", "hero", "legend")]:
        if n and n not in names:
            names.append(n)
    name_tags = [f"#{style._camel(n)}" for n in names[:2]]
    ev_tags = []
    for e in (facts or {}).get("events") or []:
        for h in e.get("hashtags") or []:
            h = "#" + str(h).lstrip("#")
            if h.casefold() not in {x.casefold() for x in ev_tags}:
                ev_tags.append(h)
    out: list[str] = []

    def add(t: str | None) -> None:
        t = "#" + str(t or "").lstrip("#").replace(" ", "")
        if len(t) > 2 and t.casefold() not in {o.casefold() for o in out} and not analyze.has_profanity(t) \
                and t.lstrip("#").casefold() not in platformtext.profiles.PLATFORM_DEFAULTS["tiktok"]["banned"] \
                and not (forbidden and forbidden(t)) and not banned(t):
            out.append(t)

    lead = [name_tags[0] if name_tags else None, game_tag, ev_tags[0] if ev_tags else None]
    for t in lead:
        add(t)
    for t in name_tags[1:] + ev_tags[1:3]:
        add(t)
    for t in core:
        add(t)
    if fmt == "short":
        for t in (g.get("shorts_cores") or {}).get(gid or "") or [gt.get("short"), "#Shorts"]:
            add(t)
    else:
        add(gt.get("long"))
    for t in list(gt.get("extra") or []) + list(style.MOOD_TAGS.get(moment or "", [])) + [gt.get("long"), gt.get("short")]:
        if len(out) >= lo:
            break
        add(t)
    if fmt == "short" and not any(t.casefold() == "#shorts" for t in out):
        out = out[: hi - 1] + ["#Shorts"]
    return out[:hi]


def tags(g: dict, *, gid: str | None, game_name: str, facts: dict | None, champion: str | None,
         bank_tags=(), fmt: str = "short") -> list[str]:
    """YouTube Studio tags: the guide's fixed tags for this game + names / events of the clip, 12-14, <= 500 chars."""
    from . import style

    champion = my_champion(facts, champion)

    lo, hi = g["rules"]["tags"]
    gt = style.game_tags(gid, game_name) if gid else {}
    short = (gt.get("label") or game_name or "").strip()
    out: list[str] = []

    def length(xs: list[str]) -> int:
        return sum(len(x) + (2 if " " in x else 0) for x in xs) + max(0, len(xs) - 1)

    def add(t: str | None) -> None:
        t = " ".join(str(t or "").replace("#", "").split())[:80]
        if len(t) >= 2 and t.casefold() not in {o.casefold() for o in out} and not banned(t) \
                and length(out + [t]) <= guide_mod.TAGS_CHARS and len(out) < hi:
            out.append(t)

    fixed = [t for t in g.get("fixed_tags") or [] if guide_mod.text_game(t) in (gid, None)]
    names = []
    for t in (facts or {}).get("terms") or []:
        if isinstance(t, dict) and t.get("kind") in ("champion", "champions", "agent", "operator", "character", "hero", "legend"):
            names.append(t["term"])
    if champion and champion not in names:
        names.insert(0, champion)
    if fixed:
        add(fixed[0])
    for n in names[:2]:
        add(f"{short} {n}".strip())
        add(f"{n} oynanış")
    for e in (facts or {}).get("events") or []:
        for t in e.get("tags") or []:
            add(t)
    for t in fixed[1:]:
        add(t)
    if g.get("channel_name") and short:
        add(f"{g['channel_name']} {short}")
    for t in list(bank_tags or []):
        add(t)
    for t in ([f"{game_name} Türkçe", f"{short} oynanış", f"{game_name} gameplay", f"{short} Türkçe",
               f"{short} komik anlar", f"{short} en iyi anlar", f"{game_name} TR"] if game_name else []) \
            + ([f"{short} shorts"] if fmt == "short" else [f"{game_name} uzun video"] if game_name else []):
        if len(out) >= lo:
            break
        add(t)
    return out

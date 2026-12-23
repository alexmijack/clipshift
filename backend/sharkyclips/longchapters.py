"""The long video's YouTube chapters (1.2.109): where they start, and their names in the content language.

Where: the big moments of the match (first blood, multikills, ace, dragon, baron, team fights, the result), the
best clips, and where the talk changes its subject. A chapter starts with the lead-in of its moment, never in the
middle of a kept part's sentence. YouTube's rules: the first one at 0:00, at least three, each at least 10 s.

Names (1.2.113, titles/chapternames.py): hand-written ones (titles/chapterbook.py) that are true for what certainly
happened there; the local AI feels which of them fits what was said, and writes one itself only where nothing is certain. A name you typed ("mine") is never written over. Everything is kept in source time, so
taking a cut back only moves the numbers.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from .longedit import fights, to_out
from .longfacts import Facts
from .project import Project

MIN_S = 10.0  # YouTube
EASY_S = 25.0  # shorter chapters are only used in a short video
MAX_N = 12

HEAD = {"en": "Chapters", "tr": "Bölümler", "es": "Capítulos", "pt": "Capítulos", "de": "Kapitel", "fr": "Chapitres",
        "hu": "Fejezetek", "ru": "Главы", "ar": "الفصول", "zh": "章节", "ja": "チャプター", "pl": "Rozdziały"}
KEYS = ("intro", "start", "first_blood", "kill", "multi2", "multi3", "multi4", "multi5", "ace", "dragon", "baron",
        "steal", "fight", "win", "loss", "end", "part")
NAMES = {
    "en": ("Intro", "The match starts", "First blood", "A good kill", "Double kill", "Triple kill", "Quadra kill",
           "Penta kill", "Ace", "Dragon fight", "Baron", "Stolen objective", "Team fight", "The win is ours", "Not this time",
           "The end", "Part {n}"),
    "tr": ("Giriş", "Maç başlıyor", "İlk kan", "Güzel bir skor", "Double kill", "Triple kill", "Quadra kill",
           "Penta kill", "Ace", "Ejderha mücadelesi", "Baron", "Çalınan hedef", "Takım savaşı", "Zafer bizim", "Bu sefer olmadı",
           "Maç sonu", "{n}. kısım"),
    "es": ("Intro", "Empieza la partida", "Primera sangre", "Una buena baja", "Doble baja", "Triple baja",
           "Cuádruple baja", "Pentakill", "Ace", "Pelea por el dragón", "Barón", "Objetivo robado",
           "Pelea de equipo", "La victoria es nuestra", "Esta vez no pudo ser", "El final", "Parte {n}"),
    "pt": ("Introdução", "A partida começa", "Primeiro abate", "Um bom abate", "Abate duplo", "Abate triplo",
           "Abate quádruplo", "Pentakill", "Ace", "Luta pelo dragão", "Barão", "Objetivo roubado",
           "Luta de equipe", "A vitória é nossa", "Dessa vez não deu", "O final", "Parte {n}"),
    "de": ("Intro", "Das Match beginnt", "First Blood", "Ein guter Kill", "Doppelkill", "Dreifachkill",
           "Vierfachkill", "Pentakill", "Ace", "Kampf um den Drachen", "Baron", "Gestohlenes Ziel", "Teamkampf",
           "Der Sieg gehört uns", "Diesmal nicht", "Das Ende", "Teil {n}"),
    "fr": ("Intro", "La partie commence", "Premier sang", "Un beau kill", "Doublé", "Triplé", "Quadruplé",
           "Pentakill", "Ace", "Combat pour le dragon", "Baron", "Objectif volé", "Combat d'équipe", "La victoire est à nous",
           "Pas cette fois", "La fin", "Partie {n}"),
    "hu": ("Bevezető", "Kezdődik a meccs", "Első vér", "Egy jó ölés", "Dupla ölés", "Tripla ölés", "Négyes ölés",
           "Pentakill", "Ace", "Harc a sárkányért", "Báró", "Ellopott célpont", "Csapatharc", "Miénk a győzelem", "Ezúttal nem jött össze",
           "A vége", "{n}. rész"),
    "ru": ("Вступление", "Матч начинается", "Первая кровь", "Хорошее убийство", "Двойное убийство",
           "Тройное убийство", "Квадра-килл", "Пентакилл", "Эйс", "Битва за дракона", "Барон", "Украденная цель",
           "Командный бой", "Победа наша", "В этот раз не вышло", "Финал", "Часть {n}"),
    "ar": ("المقدمة", "بداية المباراة", "أول قتل", "قتل جميل", "قتل ثنائي", "قتل ثلاثي", "قتل رباعي",
           "قتل خماسي", "إبادة الفريق", "معركة التنين", "البارون", "هدف مسروق", "معركة جماعية", "الفوز لنا",
           "ليس هذه المرة", "النهاية", "الجزء {n}"),
    "zh": ("开场", "比赛开始", "第一滴血", "漂亮的击杀", "双杀", "三杀", "四杀", "五杀", "团灭", "争夺小龙", "大龙",
           "抢龙", "团战", "我们赢了", "这次差一点", "结尾", "第{n}部分"),
    "ja": ("オープニング", "試合開始", "ファーストブラッド", "ナイスキル", "ダブルキル", "トリプルキル",
           "クアドラキル", "ペンタキル", "エース", "ドラゴン争奪戦", "バロン", "オブジェクトスティール", "集団戦",
           "勝利は私たちのもの", "今回は届かず", "エンディング", "パート{n}"),
    "pl": ("Wstęp", "Mecz się zaczyna", "Pierwsza krew", "Dobre zabójstwo", "Podwójne zabójstwo",
           "Potrójne zabójstwo", "Poczwórne zabójstwo", "Pentakill", "As", "Walka o smoka", "Baron",
           "Skradziony cel", "Walka drużynowa", "Zwycięstwo jest nasze", "Tym razem się nie udało", "Koniec", "Część {n}"),
}


def name(key: str, lang: str, n: int = 0) -> str:
    table = NAMES.get(lang) or NAMES["en"]
    return table[KEYS.index(key)].replace("{n}", str(n))


# ===================================================================== where


def event_key(e: dict) -> str | None:
    k = e.get("kind")
    if e.get("steal"):
        return "steal"
    if k == "multikill":
        return f"multi{max(2, min(5, int(e.get('n') or 2)))}"
    return k if k in ("first_blood", "kill", "ace", "dragon", "baron") else None


def subject_changes(f: Facts, words: list[dict], win: float = 60.0) -> list[tuple[float, float]]:
    """(time, how clearly the subject changes 0-1) at sentence starts: the words of the minute after share little
    with those of the minute before."""
    toks = [(float(w["start"]), re.sub(r"\W+", "", str(w["word"])).casefold()) for w in words]
    toks = [(t, x[:6]) for t, x in toks if len(x) >= 4]  # (the stem: endings change, the subject doesn't)
    common = {x for x, n in Counter(x for _, x in toks).most_common(max(10, len(set(x for _, x in toks)) // 50))}
    toks = [(t, x) for t, x in toks if x not in common]
    out = []
    last = -1e9
    for a, _b in f.lines:
        if a - last < 8 or a < 20:
            continue
        last = a
        x = Counter(w for t, w in toks if a - win <= t < a)
        y = Counter(w for t, w in toks if a <= t < a + win)
        if sum(x.values()) < 12 or sum(y.values()) < 12:
            continue
        dot = sum(v * y[w] for w, v in x.items())
        out.append((a, 1 - dot / math.sqrt(sum(v * v for v in x.values()) * sum(v * v for v in y.values()))))
    return out


def points(f: Facts, plan: dict, clip_names: dict[str, str] | None = None, words: list[dict] | None = None,
           result: str | None = None) -> list[dict]:
    """[{src (the moment), lead (where the chapter begins), w, key?, clip?, what}] in source time, unspaced."""
    out = []
    for e in f.events:
        key, w = event_key(e), float(e["w"])
        if key is None or w < 14:
            continue
        start = float(e["start"]) if e.get("start") is not None else float(e["t"])
        out.append({"src": float(e["t"]), "lead": start - 8.0, "w": w, "key": key, "side": e.get("side", "me")})
    for a, b in fights(f.events):
        out.append({"src": (a + b) / 2, "lead": a - 4.0, "w": 20.0, "key": "fight"})
    for c in f.clips:
        if c["score"] >= 30 or c["manual"]:
            out.append({"src": c["peak"], "lead": c["start"], "w": 10 + 0.3 * c["score"], "clip": c["id"],
                        "name": (clip_names or {}).get(c["id"])})
    for t in f.results:
        key = {"win": "win", "lose": "loss"}.get(str(result or "").lower(), "end")
        out.append({"src": t, "lead": t - 6.0, "w": 30.0, "key": key})
    for a, _b in f.spans:
        out.append({"src": a + 3, "lead": a, "w": 18.0, "key": "start"})
    out += [{"src": t, "lead": t, "w": 4 + 10 * d} for t, d in subject_changes(f, words or []) if d > 0.8]
    return out


def place(f: Facts, plan: dict, pts: list[dict]) -> list[dict]:
    """The chapters: [{src, t (in the long video), ...}], the first at 0:00, or [] when YouTube would refuse them."""
    total = float(plan["duration"])
    if total < 3 * MIN_S:
        return []
    want = min(MAX_N, max(3, round(total / 75)))
    gap = max(MIN_S, min(EASY_S, total / 8))
    fps = plan["fps"][0] / plan["fps"][1]
    parts = [s for s in plan["segments"] if not s.get("open")]
    starts = [(s["fa"] / fps, s["out"] / fps, s.get("jump") or 0.0) for s in parts]

    def begin(p: dict) -> float | None:
        """Where the chapter starts in the video: the kept part's first frame when it begins just before."""
        t = to_out(plan, p["lead"], after=True)
        at = to_out(plan, p["src"])
        if at is None or t is None or t > at:
            return None
        if p.get("key") in ("win", "loss", "end"):
            return min(t, total - MIN_S - 0.5)
        near = [o for s, o, _j in starts if o <= at and at - 35 <= o and abs(o - t) < 12]
        if near:
            return min(near, key=lambda o: abs(o - t))
        line = next((a for a, _b in reversed(f.lines) if a <= p["lead"] + 1.5), None)
        o = to_out(plan, line - 0.1) if line is not None and p["lead"] - line < 6 else None
        return o if o is not None else t

    taken = [{"src": starts[0][0] if starts else 0.0, "t": 0.0, "key": "intro", "w": 99.0}]
    cands = [{**p, "t": b} for p in pts if (b := begin(p)) is not None]
    cands += [{"src": s, "t": o, "w": min(8.0, 2 + j / 30)} for s, o, j in starts[1:]]  # a jump in time

    def fits(p: dict, g: float) -> bool:
        end = p.get("key") in ("win", "loss", "end")  # the result may be short: it is the end
        return g <= p["t"] <= total - (MIN_S if end else g) and all(abs(p["t"] - x["t"]) >= g for x in taken)

    for p in sorted(cands, key=lambda p: (-p["w"], p["t"])):
        if len(taken) < want and p["w"] >= 9 and fits(p, gap):
            taken.append(p)
    while len(taken) < MAX_N:  # no chapter runs for ages
        taken.sort(key=lambda p: p["t"])
        edges = [p["t"] for p in taken] + [total]
        i = max(range(len(taken)), key=lambda i: edges[i + 1] - edges[i])
        a, b = edges[i], edges[i + 1]
        if b - a <= max(150.0, total / 5) and len(taken) >= 3:
            break
        mid = [p for p in cands if a + gap <= p["t"] <= b - gap and fits(p, gap)]
        if not mid:
            if len(taken) >= 3 or b - a < 2 * MIN_S:
                break
            mid = [{"src": _source(plan, (a + b) / 2), "t": (a + b) / 2, "w": 0.0}]
        taken.append(max(mid, key=lambda p: p["w"] - abs(p["t"] - (a + b) / 2) / max(1.0, b - a) * 10))
    taken.sort(key=lambda p: p["t"])
    return [{**p, "t": round(p["t"], 2)} for p in taken] if len(taken) >= 3 else []


def _source(plan: dict, t: float) -> float:
    fps = plan["fps"][0] / plan["fps"][1]
    for s in reversed(plan["segments"]):
        if t * fps >= s["out"]:
            return (s["fa"] + t * fps - s["out"]) / fps
    return 0.0


def moved(plan: dict, saved: list[dict]) -> list[dict]:
    """The same chapters after you changed a cut: new times; one whose moment is gone, or that got too short,
    joins the one before."""
    total = float(plan["duration"])
    out: list[dict] = []
    for c in saved:
        t = 0.0 if not out else to_out(plan, float(c.get("at", c["src"])), after=True)
        if t is None or (out and (t - out[-1]["t"] < MIN_S or total - t < MIN_S)):
            continue
        out.append({**c, "t": round(t, 2)})
    return out if len(out) >= 3 else []


# ===================================================================== names


def parts(plan: dict, a: float, b: float) -> list[tuple[float, float]]:
    """The pieces of the recording (source time) the long video shows between a and b."""
    fps = plan["fps"][0] / plan["fps"][1]
    out = []
    for s in plan["segments"]:
        if s.get("open"):
            continue
        o, n = s["out"] / fps, (s["fb"] - s["fa"]) / fps
        if o + n > a and o < b:
            out.append((s["fa"] / fps + max(0.0, a - o), s["fa"] / fps + min(n, b - o)))
    return out


def _excerpt(plan: dict, words: list[dict], a: float, b: float, limit: int = 420) -> str:
    """What is said in the long video between a and b: all of a short chapter, else its start, middle and end."""
    from .analyze import scrub_profanity

    got = [str(w["word"]).strip() for x, y in parts(plan, a, b) for w in words if x <= w["start"] < y]
    text = scrub_profanity(" ".join(got))
    if len(text) <= limit:
        return text
    third = limit // 3
    mid = len(text) // 2
    return " ... ".join(x.split(" ", 1)[-1].rsplit(" ", 1)[0] for x in (" " + text[:third], text[mid - third // 2:mid + third // 2],
                                                                         text[-third:] + " "))


def check_name(text: str, lang: str, used: set[str]) -> str | None:
    """None = a good chapter name, else what is wrong."""
    from .analyze import _script_ok, has_profanity
    from .titles import lexicon, locales, natural

    t = text.strip()
    if not 2 <= len(t) <= 48:
        return "2-48 characters"
    if lexicon.strip_emoji(t).strip() != t or re.search(r"[#\"“”«»|\n]|\d:\d\d", t):
        return "no emoji, quotes, hashtags or times"
    if t.casefold() in used:
        return "every name once"
    if has_profanity(t) or "*" in t:
        return "no swearing"
    if natural.hype(t, lang) or natural.asks_viewer(t, lang) or natural.DASH.search(t):
        return "plain words: no clickbait, no question to the viewer"
    if not _script_ok(lang, [t], 1) or locales.wrong_language(t, lang):
        return "the wrong language"
    if t.isupper() and len(t) > 6 and lang not in ("zh", "ja", "ar"):
        return "not all in capitals"
    return None


def _facts_of(c: dict) -> dict:
    """The chapter's certain facts (a caller without them: from its event alone)."""
    key = c.get("key")
    return c.get("h") or {"claims": {key} if key else set(), "lines": [], "champions": set(), "mood": ""}


def names_for(chaps: list[dict], lang: str, champion: str | None = None, avoid=()) -> list[list[str]]:
    """Per chapter every hand-written name that is true for it, the best first (titles/chapterbook.py)."""
    from .titles import chapternames

    old = {x.casefold() for x in avoid}
    out: list[list[str]] = []
    seen: set[str] = set()
    for i, c in enumerate(chaps):
        h = _facts_of(c)
        got = chapternames.options(c, h, lang, first=i == 0, champion=champion, base=lambda k: name(k, lang), seen=seen)
        seen |= {k for k, on in (("kill", h.get("kills")), ("fight", h.get("fights"))) if on}
        got = [x for x in got if check_name(x, lang, set()) is None]
        out.append([x for x in got if x.casefold() not in old] or got)
    return out


def settle(chaps: list[dict], wishes: list[list[str]], lang: str) -> list[str]:
    """One name per chapter, every name once: the first free one of its wishes; yours ("mine") always stays."""
    used = {str(c["mine"]).casefold() for c in chaps if c.get("mine")}
    # a chapter with one name only gets it before one that has a choice
    out: dict[int, str] = {i: str(c["mine"]) for i, c in enumerate(chaps) if c.get("mine")}
    for i in sorted((i for i in range(len(chaps)) if i not in out), key=lambda i: (len(wishes[i]) > 1, i)):
        x = next((x for x in wishes[i] if x.casefold() not in used), None) or name("part", lang, i + 1)
        out[i] = x
        used.add(x.casefold())
    return [out[i] for i in range(len(chaps))]


def plain_names(chaps: list[dict], lang: str, champion: str | None = None, avoid=()) -> list[str]:
    """Names without the AI: the event and how it felt, the clip's title, or "Part n"."""
    wishes = [got or ([str(c["name"])] if c.get("name") and check_name(str(c["name"]), lang, set()) is None else [])
              for c, got in zip(chaps, names_for(chaps, lang, champion, avoid))]
    return settle(chaps, wishes, lang)


def write_names(model, chaps: list[dict], plan: dict, words: list[dict], lang: str, about: str = "", gid: str | None = None,
                champion: str | None = None, avoid: list[str] | None = None) -> list[str]:
    """The AI feels which of the true names fits each chapter; where nothing is certain it writes one (checked)."""
    from .titles import chapternames

    avoid = avoid or []
    total = float(plan["duration"])
    said = [_excerpt(plan, words, c["t"], chaps[i + 1]["t"] if i + 1 < len(chaps) else total) for i, c in enumerate(chaps)]
    wishes = names_for(chaps, lang, champion, avoid)
    rows = [(i + 1, chapternames.fact_line(_facts_of(c)), said[i], wishes[i][:9]) for i, c in enumerate(chaps)
            if len(wishes[i]) > 1 and not c.get("mine")]
    if rows:
        try:
            for n, k in chapternames.pick(model, rows, about, 0.7 if avoid else 0.2).items():
                w = wishes[n - 1]
                wishes[n - 1] = [w[k], *w[:k], *w[k + 1:]]
        except Exception:  # noqa: BLE001 - the order by the facts is fine too
            pass
    unknown = [i for i, c in enumerate(chaps) if not c.get("mine") and not _facts_of(c)["lines"] and not c.get("key")]
    if unknown:
        for i, xs in _free_names(model, unknown, said, lang, about, gid, avoid).items():
            wishes[i] = [*xs, *wishes[i]]
    for i in unknown:
        c = chaps[i]
        if c.get("name") and check_name(str(c["name"]), lang, set()) is None:
            wishes[i] = [*wishes[i], str(c["name"])]
    return settle(chaps, wishes, lang)


def _free_names(model, which: list[int], said: list[str], lang: str, about: str, gid: str | None, avoid: list[str]) -> dict[int, list[str]]:
    """The AI's own names for parts nothing is certain about: asked twice, only what passes every check."""
    from .analyze import lang_name
    from .titles import chapternames, quality

    which = [i for i in which if len(said[i]) >= 60]
    out: dict[int, list[str]] = {}
    notes = ""
    allowed = quality.project_allowed(gid, lang)
    for attempt in range(2):
        todo = [i for i in which if i not in out]
        if not todo:
            break
        schema = {"type": "object", "required": ["names"], "properties": {"names": {
            "type": "array", "items": {"type": "string"}, "minItems": len(todo), "maxItems": len(todo)}}}
        system, prompt = chapternames.free_task([f"{k + 1}. {said[i]}" for k, i in enumerate(todo)], lang_name(lang), about, avoid, notes)
        try:
            got = model.json(system, prompt, schema, temperature=0.4 + 0.2 * attempt, num_predict=600)
        except Exception:  # noqa: BLE001 - the plain names are always there
            break
        bad, fresh = [], []
        for k, (i, raw) in enumerate(zip(todo, got.get("names") or [])):
            t = re.sub(r"^\s*\d+\s*[.):]\s*", "", " ".join(str(raw).split())).strip(" .,:;-!")
            err = "the old name again" if t.casefold() in {x.casefold() for x in avoid} else check_name(t, lang, set())
            err = err or chapternames.untrue(t, said[i], lambda x: quality.champion_in(x, gid))
            err = err or next(iter(quality.problems(t, lang=lang, allowed=allowed, reliable=None)), None)
            if err is None:
                fresh.append((k, i, t))
            else:
                bad.append(f"{k + 1} ({err})")
        for (k, i, t), x in zip(fresh, quality.score(model, [t for _k, _i, t in fresh], lang)):
            if x >= quality.SCORE_MIN:
                out[i] = [t]
            else:
                bad.append(f"{k + 1} (not how people say it)")
        notes = "\nLast time these were wrong: " + ", ".join(bad[:8]) + "." if bad else ""
    return out


# ===================================================================== text


def text(items: list[dict], lang: str) -> str:
    """The block for the description (YouTube reads the "0:00 Name" lines)."""
    from .fullvideo import fmt_ts

    if not items:
        return ""
    return f"⏱️ {HEAD.get(lang, HEAD['en'])}:\n" + "\n".join(f"{fmt_ts(x['t'])} {x['label']}" for x in items)


def make(project: Project, f: Facts, plan: dict, lang: str, model=None, about: str = "", saved: list[dict] | None = None) -> list[dict]:
    """[{t, label, src, at}] for this plan (at = the chapter's start in source time). saved: the chapters stay where they
    are and only get new names (never the old ones again, never over one you typed)."""
    from .game import lolmatch
    from .titles import banks, chapternames
    from .web import state

    words = [w for s in (project.load_transcript().get("segments") or []) for w in s.get("words") or []] \
        if project.transcript_path.is_file() else []
    hl = state.load_highlights(project) or {}
    names = {}
    for c in hl.get("candidates") or []:
        t = ((c.get("publish") or {}).get("titles") or [""])[0]
        if t:
            from .fullvideo import _short_label

            names[c["id"]] = _short_label(t, 44).rstrip("…")
    frame = lolmatch.match_frame(project) or {}
    result = next((r.get("result") for r in reversed(frame.get("results") or [])), None)
    if saved is None:
        chaps = place(f, plan, points(f, plan, names, words, result))
    else:
        chaps = [{**c, "side": c.get("side") or _side(f, c), "name": names.get(str(c.get("clip"))),
                  "mine": c["label"] if c.get("mine") else None} for c in saved]
    if not chaps:
        return []
    total, fs = float(plan["duration"]), fights(f.events)
    for i, c in enumerate(chaps):
        end = chaps[i + 1]["t"] if i + 1 < len(chaps) else total
        c["h"] = chapternames.happened(f.events, f.peaks, fs, parts(plan, c["t"], end), result, f.results)
        if c.get("key"):
            c["h"]["claims"].add(c["key"])
    old = [str(c["label"]) for c in saved or [] if not c.get("mine")]
    hero = (lolmatch.load(project) or {}).get("champion")
    if model is not None:
        about += f"\nThe player plays {hero}." if hero else ""
        labels = write_names(model, chaps, plan, words, lang, about, banks.project_game(project)["id"], hero, old)
    else:
        labels = plain_names(chaps, lang, hero, old)
    return [{"t": c["t"], "label": lb, "src": round(c["src"], 2), "at": c.get("at", round(_source(plan, c["t"] + 0.001), 3)),
             **{k: c[k] for k in ("key", "clip", "side") if c.get(k)}, **({"mine": True} if c.get("mine") else {})}
            for c, lb in zip(chaps, labels, strict=True)]


def _side(f: Facts, c: dict) -> str | None:
    """Whose event it was (chapters saved before 1.2.113 don't say it)."""
    e = next((e for e in f.events if c.get("key") and event_key(e) == c["key"] and abs(float(e["t"]) - float(c["src"])) < 2), None)
    return None if e is None else str(e.get("side") or "me")

"""Title and description of a whole match / stream as ONE long video (1.2.109), without a style of the creator's own.

The old long texts followed a fixed sample style (six titles in capitals, "... ile karşınızdayım!", "don't forget to
subscribe"): from a whole match the small local model made loud nonsense of it. Here it gets few, certain facts (the
champion, kills / deaths / assists and the result from the match data, the strongest moments) and the natural rules of
1.2.104 (titles/natural.py, titles/profiles.py); what reads AI-written, invented or wrong is dropped, and a plain title
from the facts alone ("Viktor, pentakill | League of Legends", "Kayle ile maçın en iyi anları") is always there.
"""

from __future__ import annotations

import re

from . import lexicon, natural, profiles, quality, style

N_DRAFT, N_TITLES = 8, 3
MIN_LEN, MAX_LEN, MAX_WORDS = 18, 80, 14
MULTI = {2: "double kill", 3: "triple kill", 4: "quadra kill", 5: "pentakill"}

# two plain titles per language around a champion / game name ({n}): always right, never loud
PLAIN = {
    "en": ("The whole {n} match, only the good parts", "The best moments of my {n} match"),
    "tr": ("{n} ile maçın en iyi anları", "{n} ile maçın tamamı, boş kısımlar olmadan"),
    "es": ("Los mejores momentos de mi partida con {n}", "La partida con {n}, sin las partes aburridas"),
    "pt": ("Os melhores momentos da minha partida de {n}", "A partida de {n} sem as partes paradas"),
    "de": ("Die besten Momente aus meinem Match mit {n}", "Das ganze Match mit {n}, ohne Leerlauf"),
    "fr": ("Les meilleurs moments de ma partie avec {n}", "Toute la partie avec {n}, sans les temps morts"),
    "hu": ("A legjobb pillanatok a meccsemből: {n}", "A teljes meccs üresjárat nélkül: {n}"),
    "pl": ("Najlepsze momenty z mojego meczu: {n}", "Cały mecz bez nudnych fragmentów: {n}"),
    "ru": ("Лучшие моменты моего матча: {n}", "Весь матч без скучных мест: {n}"),
    "ar": ("أفضل لحظات مباراتي مع {n}", "المباراة كاملة مع {n} بدون الأجزاء المملة"),
    "zh": ("{n} 这局的精彩时刻", "{n} 整局比赛，只留好看的部分"),
    "ja": ("{n} の試合、いい場面だけ", "{n} の試合をまるごと、見どころだけ"),
}
PLAIN_BODY = {
    "en": "My match with {n} from start to finish. I cut out the quiet parts and the waiting, the good moments stayed in.",
    "tr": "{n} ile baştan sona bir maç. Sessiz kısımları ve beklemeleri çıkardım, güzel anlar kaldı.",
    "es": "Mi partida con {n} de principio a fin. Quité los silencios y las esperas, y dejé los buenos momentos.",
    "pt": "Minha partida de {n} do começo ao fim. Tirei as partes em silêncio e as esperas, ficaram os bons momentos.",
    "de": "Mein Match mit {n} von Anfang bis Ende. Stille Stellen und Wartezeiten sind raus, die guten Momente sind drin.",
    "fr": "Ma partie avec {n} du début à la fin. J'ai enlevé les silences et les attentes, les bons moments sont restés.",
    "hu": "Egy teljes meccs az elejétől a végéig: {n}. A csendes részeket és a várakozást kivágtam, a jó pillanatok maradtak.",
    "pl": "Mój mecz od początku do końca: {n}. Wyciąłem ciszę i czekanie, dobre momenty zostały.",
    "ru": "Мой матч от начала до конца: {n}. Тишину и ожидание я вырезал, хорошие моменты остались.",
    "ar": "مباراتي مع {n} من البداية إلى النهاية. أزلت الأجزاء الهادئة والانتظار وبقيت اللحظات الجميلة.",
    "zh": "{n} 这局从头到尾。安静的部分和等待都剪掉了，好看的时刻都在。",
    "ja": "{n} の試合を最初から最後まで。静かな部分と待ち時間はカットして、いい場面を残しました。",
}
EVENT_RANK = ("penta", "quadra", "ace", "steal", "clutch", "1v", "triple", "baron", "dragon", "shutdown")

SCHEMA = {"type": "object", "required": ["titles", "description"], "properties": {
    "titles": {"type": "array", "minItems": N_DRAFT, "maxItems": N_DRAFT, "items": {"type": "string"}},
    "description": {"type": "string"}}}


def match_facts(project) -> dict | None:
    """The match as the game's own data tells it (None: none, or several matches in one recording)."""
    from ..project import read_json

    p = project.dir / "game_events.json"
    try:
        d = read_json(p) if p.is_file() else {}
    except Exception:  # noqa: BLE001 - a broken file = no match data
        return None
    inside = [m for m in d.get("matches") or [] if m.get("inside")]
    if not d.get("used") or len(inside) != 1:
        return None
    mine = [e for e in d.get("timeline") or [] if e.get("side") == "me"]
    kills = [e for e in mine if e["kind"] == "kill"]
    multi = max([int(e.get("n") or 0) for e in mine if e["kind"] == "multikill"] or [0])
    return {"champion": inside[0].get("champion"), "result": str(inside[0].get("result") or "").lower(),
            "kills": sum(1 for e in kills if not e.get("assist")), "assists": sum(1 for e in kills if e.get("assist")),
            "deaths": sum(1 for e in mine if e["kind"] == "death"), "multi": MULTI.get(min(multi, 5), "")}


def facts_lines(m: dict | None, minutes: float) -> str:
    if not m:
        return f"- The recording is {minutes:.0f} minutes long."
    out = [f"- You played {m['champion']}." if m.get("champion") else "",
           f"- Your score in this match: {m['kills']} kills, {m['deaths']} deaths, {m['assists']} assists.",
           f"- Your best multikill: {m['multi']}." if m.get("multi") else "",
           {"win": "- Your team won.", "lose": "- Your team lost."}.get(m.get("result") or "", ""),
           f"- The match took about {minutes:.0f} minutes."]
    return "\n".join(x for x in out if x)


def ranked(events: list[dict]) -> list[dict]:
    """The biggest moment first (a pentakill before a shutdown)."""
    def rank(e: dict) -> int:
        k = f"{e.get('key')} {e.get('label')}".lower()
        return next((i for i, w in enumerate(EVENT_RANK) if w in k), len(EVENT_RANK))

    return sorted(events, key=rank)


def plain_titles(m: dict | None, game_name: str, names: list[str], event: str, stream_title: str, lang: str) -> list[str]:
    """Titles made of the facts alone: right in every language."""
    who = (m or {}).get("champion") or (names[0] if names else "")
    name = who or game_name
    if not name:
        return [stream_title]
    event = ((m or {}).get("multi") or event).lower()
    out = [x.format(n=name) for x in PLAIN.get(lang, PLAIN["en"])]
    if who and event:
        out.insert(0, f"{who}, {event}" + (f" | {game_name}" if game_name else ""))
    if m and who and m["kills"] + m["assists"] > m["deaths"]:
        out.append(f"{who} {m['kills']}/{m['deaths']}/{m['assists']}" + (f" | {game_name}" if game_name else ""))
    return out


def task(*, lang: str, lang_label: str, game_name: str, facts: str, moments: list[str], bad: list[str]) -> str:
    bullets = "\n".join(f"- {x}" for x in moments)
    tr = (" Never put a suffix with an apostrophe on a name (not \"Ahri'yi\", \"Dragon'u\"): write \"Ahri ile\", or leave the name "
          "out.") if lang == "tr" else ""
    again = "\nLast time these were wrong, don't repeat the mistakes:\n" + "\n".join(f"- {x}" for x in bad[:6]) if bad else ""
    return f"""You cut your own recording of {game_name or "a stream"} into one long YouTube video (10-15 minutes, not a Short).

CERTAIN FACTS
{facts}

WHAT HAPPENS IN IT (notes of somebody who watched it; names in them can be misheard)
{bullets}

{profiles.prompt_block(lang)}

Write in {lang_label} only, as the player, in the first person ("I", "we"):

1. "titles": {N_DRAFT} different titles for the whole video. Each one is ONE short, correct, everyday sentence or phrase of 4-11 words that
a viewer understands without having seen the video. Build it from the certain facts or from ONE clear moment. Simple grammar, like a person
talking to a friend. Not a list of several moments. No names of teammates, no quotes, no words you are not sure of, no clickbait, no
question to the viewer, no hashtags.{tr}

2. "description": 2 or 3 short sentences: what you played, how it went, one moment worth watching. Only things from above. No greeting, no
"in this video", no request to watch, like, comment or subscribe, no emojis, no hashtags.{again}"""


def title_problem(text: str, *, lang: str, allowed: set[str], forbidden, rude, m: dict | None) -> str | None:
    core = style.strip_emojis(text).strip()
    if not MIN_LEN <= len(core) <= MAX_LEN and lang not in ("zh", "ja"):
        return "too short or too long"
    if len(core.split()) > MAX_WORDS:
        return "too many words"
    if rude(text):
        return "swearing"
    if forbidden(text):
        return "names another game"
    # 1.2.122: the modern Short title form (20-40 characters, one word in capitals) is for Shorts, not the long video
    errs = natural.problems(text, lang, rules={**profiles.rules(lang), "modern": False})
    if errs:
        return errs[0]
    if quality.quotes(text):
        return "no quotes"
    errs = [e for e in quality.problems(text, lang=lang, allowed=allowed, reliable=None) if not e.startswith("too long")]
    if errs:
        return errs[0]
    if m:  # a number about the match has to be one of its numbers
        known = {m["kills"], m["deaths"], m["assists"], m["kills"] + m["assists"], 1, 2, 5}
        for n in re.findall(r"(?<![\w/])(\d{1,2})(?=\s*(?:kill|death|assist|kez|kere|defa|times|mal|veces|vezes|fois|раз))",
                            text.lower()):
            if int(n) not in known:
                return f"a wrong number ({n})"
    return None


def description_problem(text: str, *, lang: str, forbidden, rude) -> str | None:
    if not 30 <= len(text) <= 700 and not (lang in ("zh", "ja") and 12 <= len(text) <= 400):
        return "the description has 2 or 3 short sentences"
    if rude(text) or forbidden(text):
        return "the description swears or names another game"
    errs = natural.problems(text, lang, kind="description")
    return f"description: {errs[0]}" if errs else None


WATCH = re.compile(r"\b(izleyin|izlemeyi|kaçırma|watch (for|the|it|out)|enjoy|disfruta|mira(d|n)?\b|assista|schaut?|regarde[zr]?|nézd|"
                   r"obejrz|oglądaj|смотри)", re.I)


def _good_sentences(model, text: str, lang: str, allowed: set[str]) -> str:
    """Only the sentences that are right; nothing left = no description text (chapters and hashtags stay)."""
    keep = [s for s in re.findall(r"[^.!?。！？؟]+[.!?。！？؟]*", text) if s.strip() and not WATCH.search(s)
            and not [e for e in quality.problems(s, lang=lang, allowed=allowed, reliable=None, kind="description")]]
    scores = quality.score(model, [s.strip() for s in keep], lang)
    return " ".join(s.strip() for s, x in zip(keep, scores) if x >= quality.SCORE_MIN)


def write(model, *, system: str, lang: str, lang_label: str, game_name: str, m: dict | None, minutes: float,
          moments: list[str], allowed: set[str], forbidden, rude, too_similar, plain: list[str], name: str = "",
          event: str = "") -> dict:
    """{"titles": [...], "body": text, "checks": {...}}: never empty, never a title that breaks the rules."""
    rules = profiles.rules(lang)
    good: list[tuple[float, str]] = []
    bad: list[str] = []
    body = ""
    for _round in range(2):
        try:
            d = model.json(system, task(lang=lang, lang_label=lang_label, game_name=game_name, facts=facts_lines(m, minutes),
                                        moments=moments, bad=bad), SCHEMA, temperature=0.7, num_predict=900)
        except Exception:  # noqa: BLE001 - the plain texts are always there
            break
        fresh = []
        for raw in d.get("titles") or []:
            t = lexicon.strip_emoji(natural.tidy(" ".join(str(raw).split()).strip(" \"'“”"), lang, rules)).rstrip(" .")
            why = title_problem(t, lang=lang, allowed=allowed, forbidden=forbidden, rude=rude, m=m)
            if why:
                bad.append(f"{t}: {why}")
            elif not any(too_similar(t, x) for _s, x in [*good, *fresh]):
                fresh.append((0.0, t))
        scores = quality.score(model, [t for _s, t in fresh], lang)
        for s, (_z, t) in zip(scores, fresh):
            if s < quality.SCORE_MIN:
                bad.append(f"{t}: {quality.JUDGE_PROBLEM}")
            else:
                good.append((s, t))
        if not body:
            text = _good_sentences(model, lexicon.strip_emoji(" ".join(str(d.get("description") or "").split())), lang, allowed)
            why = description_problem(text, lang=lang, forbidden=forbidden, rude=rude)
            if why:
                bad.append(why)
            else:
                body = text
        if len(good) >= N_TITLES and body:
            break
    good.sort(key=lambda x: (natural.penalty(x[1], lang, rules), -x[0]))
    titles = [t for _s, t in good[:N_TITLES]]
    if plain and (event or (m or {}).get("multi") or not titles or (name and name.casefold() not in titles[0].casefold())):
        titles.insert(0, plain[0])  # what it is about goes first: your champion, your pentakill
    for t in plain:
        if t and len(titles) <= N_TITLES + 1 and t not in titles:
            titles.append(t)
    if name and (name.casefold() not in body.casefold() or len(re.findall(r"[.!?。！？؟]", body)) < 2):
        body = ""  # one loose sentence, or another champion's name: not about this match
    if not body and (name or game_name):
        body = PLAIN_BODY.get(lang, PLAIN_BODY["en"]).format(n=name or game_name)
    return {"titles": titles, "body": body, "checks": {"rejected": bad, "scores": [round(s, 2) for s, _t in good]}}

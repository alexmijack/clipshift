"""Chapter names of the long video (1.2.113): what happened and how it felt, in plain warm words.

The first version let the small local model write freely; from a raw transcript it made names that were wrong, or no
real Turkish ("Zed Yemeli Olum"). Now the facts of a chapter (the match data, or what the screen showed) choose which
hand-written names are TRUE for it (chapterbook.py, 12 languages), and the AI only feels which of them fits what was
said there. Parts of a video about which nothing is known for certain (no match: talking, another game) still get a name
from the AI, checked: spoken about, right grammar and language, no clickbait, no numbers.
"""

from __future__ import annotations

import re

from . import chapterbook

# words that claim something only a match can tell (all languages together: a name may mix them)
CLAIMS = {
    "multi5": r"penta|五杀|5杀|ペンタ|пента|بنتا|قتل خماسي|ötös ölés",
    "multi4": r"quadra|cu[áa]druple|qu[áa]druplo|quadrupl|vierfach|négyes ölés|квадра|رباعي|四杀|クアドラ|poczwórn|dörtlü",
    "multi3": r"triple|tripla|triplo|triplé|dreifach|hármas|тройн|трипл|ثلاثي|三杀|トリプル|potrójn|üçlü",
    "multi2": r"\bdouble|\bdoble\b|\bduplo|doppelkill|doublé|dupla ölés|двойн|дабл|ثنائي|双杀|ダブル|podwójn|ikili skor",
    "ace": r"\bace\b|эйс|エース|团灭|إبادة",
    "dragon": r"drag[oóã]|drache|sárkány|дракон|تنين|小龙|巨龙|ドラゴン|\bsmok|ejder|drake",
    "baron": r"\bbar[oóã]n|\bbarão|\bbáró|барон|بارون|大龙|男爵|バロン|nashor",
    "first_blood": r"first ?blood|ilk kan|primera sangre|primeir[oa] (abate|sangue)|premier sang|első vér|перв\w+ кров"
                   r"|أول (قتل|دم)|第一滴血|一血|ファーストブラッド|pierwsz\w krew",
    "steal": r"\bsteal|\bstole|çal(ın|dı|ma|ıyor)|\brobad|\broub|gestohl|geklaut|\bvolé|ellop|украд|مسروق|سرق|抢龙|スティール|skradzi|ukrad",
    "win": r"\bvictor|\bwins?\b|\bwon\b|zafer|kazan(dı|ıyor|ma)|galibiyet|\bgan(amos|é|a la)|vitória|vencemos|\bsieg|gewonnen|victoire"
           r"|gagn[ée]|győz|nyert|побед|выигр|الفوز|فوز|انتصار|胜利|赢|勝利|勝ち|zwycię|wygra",
    "loss": r"\bdefeat|\blost the (game|match)|\bwe lose\b|bozgun|yenilgi|mağlubiyet|derrota|perdemos|perdimos|niederlage|défaite"
            r"|vereség|поражен|проигр|الخسارة|خسارة|هزيمة|失败|输了|敗北|負け|porażk|przegr",
}
_CLAIMS = {k: re.compile(v, re.I) for k, v in CLAIMS.items()}
MULTI = {2: "a double kill", 3: "a triple kill", 4: "a quadra kill", 5: "a pentakill"}


def claims(text: str) -> set[str]:
    return {k for k, rx in _CLAIMS.items() if rx.search(text)}


def happened(events: list[dict], peaks: list[dict], fights: list[tuple[float, float]], parts: list[tuple[float, float]],
             result: str | None, results: list[float]) -> dict:
    """What is certain about one chapter (parts = its pieces of the recording)."""
    def inside(t: float) -> bool:
        return any(a <= t < b for a, b in parts)

    ev = [e for e in events if inside(float(e["t"]))]
    mine = [e for e in ev if e.get("side", "me") == "me"]
    got: dict = {"claims": set(), "lines": [], "us": set(), "them": set(),
                 "champions": {str(e["champion"]) for e in ev if e.get("champion")}}
    say, can = got["lines"], got["claims"]
    if any(e["kind"] == "first_blood" for e in ev):
        me = any(e["kind"] == "first_blood" for e in mine)
        us = any(e["kind"] == "first_blood" and e.get("side", "me") in ("me", "ally") for e in ev)
        got["us" if us else "them"].add("first_blood")
        say.append("you get the first kill of the match (first blood)" if me else "the first kill of the match (not yours)")
        can.add("first_blood")
    kills = sum(1 for e in mine if e["kind"] == "kill" and not e.get("assist"))
    best = max([min(5, int(e.get("n") or 2)) for e in mine if e["kind"] == "multikill"] or [0])
    if best:
        say.append(f"you get {MULTI[best]}")
        can.add(f"multi{best}")
    if kills:
        say.append(f"you get {kills} kill{'s' if kills > 1 else ''}")
    helped = sum(1 for e in mine if e["kind"] == "kill" and e.get("assist"))
    if helped:
        say.append(f"you help with {helped} kill{'s' if helped > 1 else ''}")
    died = sum(1 for e in mine if e["kind"] == "death")
    if died:
        say.append("you die once" if died == 1 else f"you die {died} times")
    n = sum(1 for a, b in fights if inside((a + b) / 2))
    if n:
        say.append("a team fight" if n == 1 else f"{n} team fights")
    for kind, what in (("ace", "ace"), ("dragon", "dragon"), ("baron", "Baron")):
        for e in ev:
            if e["kind"] != kind:
                continue
            us = e.get("side", "me") in ("me", "ally")
            can.add(kind)
            got["us" if us else "them"].add(kind)
            if e.get("steal"):
                can.add("steal")
                got["us" if us else "them"].add("steal")
                say.append(f"{'your' if us else 'the enemy'} team steals the {what}")
            elif kind == "ace":
                say.append("your team kills all five enemies (ace)" if us else "your whole team dies (ace for the enemy)")
            else:
                say.append(f"{'your' if us else 'the enemy'} team takes the {what}")
    won = {"win": "win", "lose": "loss"}.get(str(result or "").lower())
    if won and any(inside(t - 1) or inside(t) for t in results):
        can.add(won)
        got["end"] = won
        say.append("the match ends: your team wins" if won == "win" else "the match ends: your team loses")
    total = sum(b - a for a, b in parts)
    near = [p for p in peaks if inside(p["t"]) and p.get("score", 0) >= 0.35]
    laughs, loud = sum(p["kind"] == "laugh" for p in near), sum(p["kind"] == "shout" for p in near)
    mood = "laugh" if laughs >= max(1, total / 90) and laughs >= loud else "loud" if loud >= max(1, total / 60) else \
        "calm" if not near and not say else ""
    got.update(mood=mood, lines=list(dict.fromkeys(say)), kills=kills, helped=helped,
               deaths=died, fights=n, multi=best)
    return got


FEELINGS = ("funny", "tense", "hard", "proud", "calm", "chatting", "plain")


def fact_line(h: dict) -> str:
    out = list(h["lines"][:7])
    if h.get("mood"):
        out.append({"laugh": "you laugh a lot", "loud": "you get loud", "calm": "it is calm"}[h["mood"]])
    return "; ".join(out) or "nothing special on the screen"


def options(c: dict, h: dict, lang: str, *, first: bool, champion: str | None, base,
            seen: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Every name that is true for this chapter, the most fitting first. base(key) = an event's name; seen: what the
    chapters before already had ("kill", "fight"): only then "another one" is true."""
    book = chapterbook.BOOK.get(lang) or chapterbook.BOOK["en"]
    key, side = str(c.get("key") or ""), str(c.get("side") or "me")
    out: list[str] = []

    def add(*situations: str) -> None:
        for s in situations:
            again = {"kill": 1, "fight": 2}.get(s)  # the "another ..." name
            out.extend(x for i, x in enumerate(book[s]) if i != again or s in seen)

    if first:
        return list(book["intro"])
    laugh = h.get("mood") == "laugh"
    if key in ("win", "loss", "end") or h.get("end"):
        end = key if key in ("win", "loss") else h.get("end") or "end"
        add(*(["win_laugh", "win"] if end == "win" and laugh else [end]))
        return out
    if key == "start":
        out.append(base("start"))
    if key.startswith("multi"):
        e = base(key)
        if side == "me":
            out += [chapterbook.event(chapterbook.WITH, lang, e, champion)] if champion else []
            out.append(e)
        else:
            out.append(chapterbook.event(chapterbook.OURS if side == "ally" else chapterbook.THEIRS, lang, e))
        if side != "enemy":
            return out  # a big moment is what the chapter is called
    us, them = set(h.get("us") or ()), set(h.get("them") or ())
    if key in ("steal", "ace", "baron", "dragon", "first_blood"):
        (us if side in ("me", "ally") else them).add(key)
    for k in ("steal", "first_blood", "ace", "baron", "dragon"):
        if k == "first_blood" and k in us and laugh:
            add("first_laugh")
        if k in us:
            add(f"{k}_us")
        if k in them:
            add(f"{k}_them")
    if key in ("steal", "first_blood") or "first_blood" in us:
        return out
    if laugh:
        add("laugh")
    deaths, kills = h.get("deaths", 0), h.get("kills", 0)
    if deaths and (kills >= 2 or h.get("multi")):
        add("back")
    if deaths >= 2 or deaths and not kills:
        add("hard")
    if h.get("fights", 0) >= 2:
        add("fights")
    if key == "kill" or kills:
        add("kill")
    if h.get("fights") or key == "fight":
        add("fight")
    if h.get("helped", 0) >= 2:
        add("assist")
    if h.get("mood") == "loud":
        add("tense")
    if h.get("mood") == "calm":
        add("calm", "talk")
    return list(dict.fromkeys(out))


def untrue(name: str, said: str, champions) -> str | None:
    """A free name may only claim what was spoken about (champions: name -> the champion in it, or None)."""
    for c in sorted(claims(name)):
        if not _CLAIMS[c].search(said):
            return "it claims something nobody talked about"
    who = champions(name) if champions else None
    if who and who.casefold() not in said.casefold():
        return f"nobody talked about {who}"
    return "no numbers" if re.search(r"\d", name) else None


PICK_SCHEMA = {"type": "object", "required": ["chapters"], "properties": {"chapters": {"type": "array", "items": {
    "type": "object", "required": ["chapter", "feeling", "name"], "properties": {
        "chapter": {"type": "integer"}, "feeling": {"type": "string", "enum": list(FEELINGS)}, "name": {"type": "integer"}}}}}}


def pick(model, rows: list[tuple[int, str, str, list[str]]], about: str, temperature: float) -> dict[int, int]:
    """{chapter: which of its names} (rows: chapter number, facts, what was said, names)."""
    system = ("You choose the chapter names of a gamer's YouTube video. You read what happened and what was said, feel the "
              "moment with the player (funny, tense, hard, proud, calm) and take the name a warm, professional editor "
              "would choose. Answer only with JSON that matches the schema.")
    text = "\n\n".join(f"CHAPTER {n}\nhappened: {facts}\nsaid (raw, with mistakes): {said or '-'}\nnames: " +
                       " | ".join(f"{i + 1}) {x}" for i, x in enumerate(names)) for n, facts, said, names in rows)
    prompt = (f"{about}\n\n{text}\n\nFor each chapter: first the feeling, then the number of the name that fits the main event "
              "and that feeling best. A big event (a multikill, Baron, the result) is worth more than a feeling. Chapters next "
              "to each other should not sound the same.")
    got = model.json(system, prompt, PICK_SCHEMA, temperature=temperature, num_predict=90 * len(rows) + 100)
    names = {n: len(x) for n, _f, _s, x in rows}
    out = {}
    for c in got.get("chapters") or []:
        n, i = int(c.get("chapter") or 0), int(c.get("name") or 0) - 1
        if 0 <= i < names.get(n, 0):
            out.setdefault(n, i)
    return out


def free_task(rows: list[str], lang_label: str, about: str, avoid: list[str], notes: str) -> tuple[str, str]:
    system = ("You name the chapters of a creator's YouTube video, in the creator's own voice: warm, calm, professional. You "
              "never exaggerate, never mock anybody, never invent anything. Answer only with JSON that matches the schema.")
    old = f"\nThe creator did not like these names, write other ones: {'; '.join(avoid)}." if avoid else ""
    prompt = (f"{about}\n\nThe chapters, with what is said in them (a raw transcript with mistakes):\n" + "\n".join(rows) +
              f"\n\nWrite exactly {len(rows)} chapter names in {lang_label}, in the same order.\n"
              "- 2 to 5 words, correct everyday grammar: the subject of that part, like a person who was there would call it.\n"
              "- Only subjects that are really talked about. Never name a person, never copy a sentence.\n"
              "- No numbers, emojis, quotes, questions, exclamation marks or clickbait; every name is different."
              f"{old}{notes}")
    return system, prompt

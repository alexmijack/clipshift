"""1.2.122 modern titles (phase 13): the three option shapes and the safe titles in today's form.

What changed and why (docs/research/style-profiles, collect.py --lol): League creators' Shorts that do best against
their own channel's median are 20-40 characters long, written in normal sentence case, mostly without an emoji, with
the champion or the event in the first words and no "?!" / "!!". The 1.2.104-1.2.121 titles (ALL CAPS, 2 emojis,
"... ÇIKTI!") came from the app measuring its own uploads as the creator's style (titles.profiles, A1).

The three options read like three different people:
  short    -- short and to the point (<= 30 characters)
  curious  -- honest curiosity: a question I ask myself about the moment, never to the viewer, never a made-up promise
  voice    -- a natural sentence in the player's own voice (first person)

Only what the clip really shows: the event keys come from the match data / detection (quality.event_keys), the
moment from the judge; {c} is the champion of the clip or the project (never guessed). Other languages keep their
1.2.99 banks (locales), re-formed by natural.tidy / vary to the same rules.
"""

from __future__ import annotations

import hashlib
import re

LEN_LO, LEN_HI, SHORT_MAX = 20, 40, 30
SHAPES = ("short", "curious", "voice")

# event / moment -> shape -> titles ({c} = champion; a title with {c} is skipped when no champion is known)
TR: dict[str, dict[str, list[str]]] = {
    "lol_pentakill": {"short": ["{c} ile beşte beş pentakill", "Pentakill, beşi de benden"],
                      "curious": ["{c} ile bu pentakill nasıl geldi?", "Bu pentakill nasıl geldi?"],
                      "voice": ["{c} ile pentakill aldım", "{c} ile beşini de tek başıma aldım", "Beşini de tek başıma indirdim"]},
    "lol_quadrakill": {"short": ["{c} ile dörtte dört quadra", "Quadra kill, pentaya bir kala"],
                       "curious": ["{c} ile pentaya bir kişi kalmıştı", "Pentaya sadece bir kişi kalmıştı"],
                       "voice": ["{c} ile quadra kill aldım", "{c} ile dört kişiyi indirdim", "Dört kişiyi üst üste indirdim"]},
    "lol_triplekill": {"short": ["{c} ile üçte üç triple kill", "Üç kişi art arda, triple kill"],
                       "curious": ["{c} ile üç kişiyi nasıl aldım?", "Üç kişiyi nasıl tek başıma aldım?"],
                       "voice": ["{c} ile triple kill aldım", "{c} ile üç kişiyi temizledim", "Üçünü de art arda indirdim"]},
    "lol_doublekill": {"short": ["{c} ile double kill aldım", "İkisi birden, double kill"],
                       "curious": ["İkisini aynı anda nasıl aldım?"],
                       "voice": ["{c} ile iki kişiyi birden aldım", "İki kişiyi tek seferde indirdim"]},
    "lol_ace": {"short": ["ACE, rakip takım silindi"],
                "curious": ["Rakip takımı nasıl tek tek sildik?"],
                "voice": ["Ace attık, haritada kimse kalmadı"]},
    "lol_shutdown": {"short": ["{c} ile shutdown aldım", "Shutdown, ödül benim oldu"],
                     "curious": ["Ödüllü rakibi nasıl indirdim?"],
                     "voice": ["{c} ile ödüllü rakibi indirdim", "Ödüllü rakibi indirip ödülü aldım"]},
    "lol_first_blood": {"short": ["{c} ile ilk kan benden", "İlk kan bizden geldi"],
                        "curious": ["Maçın ilk kanı nasıl geldi?"],
                        "voice": ["{c} ile maçın ilk kanını aldım", "Maçın ilk kanını ben aldım"]},
    "lol_baron_steal": {"short": ["Baronu son anda çaldık"],
                        "curious": ["Baronu ellerinden nasıl aldık?"],
                        "voice": ["Baronu ellerinden son anda kaptık"]},
    "lol_dragon_steal": {"short": ["Ejderi son anda çaldık"],
                         "curious": ["Ejderi ellerinden nasıl aldık?"],
                         "voice": ["Ejderi ellerinden son anda kaptık"]},
    "lol_baron": {"short": ["Baron savaşını kazandık"],
                  "curious": ["Baron savaşı nasıl bize döndü?"],
                  "voice": ["Baronu sonunda biz aldık"]},
    "lol_victory": {"short": ["Maçı kazandık, bu iş bitti"],
                    "curious": ["Bu maçı nasıl kazandık?"],
                    "voice": ["Bu maçı sonunda kazandık"]},
    "lol_defeat": {"short": ["Bu maç elimizden kaydı"],
                   "curious": ["Bu maçı nasıl kaybettik?"],
                   "voice": ["Maçı kaybettik, bu sefer olmadı"]},
    "outplay": {"short": ["{c} ile temiz outplay", "Rakibi outplay ettim"],
                "curious": ["Bu outplay'i nasıl yaptım?"],
                "voice": ["{c} ile rakibi outplay ettim", "Rakibi tek hamleyle outplay ettim"]},
    "solo_kill": {"short": ["{c} ile solo kill aldım", "Bire birde solo kill"],
                  "curious": ["Bu bire biri nasıl kazandım?"],
                  "voice": ["Bire birde rakibi tek başıma indirdim"]},
    "tower_dive": {"short": ["Kule altına dalış yaptık"],
                   "curious": ["Kule altına dalmak doğru muydu?"],
                   "voice": ["Kule altına dalıp rakibe gittim"]},
    "baron_fight": {"short": ["Baron için savaşa girdik"],
                    "curious": ["Baron savaşı nasıl bitti?"],
                    "voice": ["Baronun başında savaşa daldık"]},
    "dragon_fight": {"short": ["Ejder için savaşa girdik"],
                     "curious": ["Ejder savaşı nasıl bitti?"],
                     "voice": ["Ejderin başında savaşa daldık"]},
    "gank": {"short": ["Pusuya düştük, gank geldi"],
             "curious": ["Bu gank nereden geldi?"],
             "voice": ["Gank geleceğini hiç görmedim"]},
    "argue": {"short": ["Takım arkadaşımla tartıştık"],
              "curious": ["Bu tartışma nereden çıktı?"],
              "voice": ["Ekiple burada sesler yükseldi"]},
    "fail": {"short": ["Öldüm ve hâlâ anlamadım"],
             "curious": ["Bu ölüm nereden geldi?", "{c} ile burada nasıl öldüm?"],
             "voice": ["Ne olduğunu anlamadan öldüm", "{c} ile ne olduğunu anlamadan öldüm"]},
    "funny": {"short": ["Ekip bu anda gülmekten koptu"],
              "curious": ["Bu ana neden bu kadar güldük?"],
              "voice": ["Bunu görünce gülmeden duramadık"]},
    "skill": {"short": ["{c} ile temiz bir hamle", "Temiz bir hamle yaptım"],
              "curious": ["Bu hamleyi nasıl yaptım?"],
              "voice": ["Bu hamleyi ben de beklemiyordum"]},
    "exciting": {"short": ["Takım savaşı bir anda başladı"],
                 "curious": ["Bu takım savaşı nasıl bitti?"],
                 "voice": ["{c} ile savaşın tam ortasındaydım", "Savaşın tam ortasında kaldım"]},
    "emotional": {"short": ["Bu an çok ağır geldi"],
                  "curious": ["Bu an neden bu kadar koydu?"],
                  "voice": ["Bunu gerçekten beklemiyordum"]},
    "rage": {"short": ["Sabrım tam burada taştı"],
             "curious": ["Bu oyun beni neden çıldırtıyor?"],
             "voice": ["Bu oyun beni yine çıldırttı"]},
    "other": {"short": ["{c} ile maçtan bir an", "Yayından kısa bir an"],
              "curious": ["Burada tam olarak ne oldu?"],
              "voice": ["{c} ile maçın ortasındayım", "Bu anı kliplemem gerekiyordu"]},
}

EN: dict[str, dict[str, list[str]]] = {
    "lol_pentakill": {"short": ["Pentakill with {c}", "Pentakill, all five down"],
                      "curious": ["How did I get this pentakill?"],
                      "voice": ["I got a pentakill on {c}", "I took all five with {c}", "I took all five on my own"]},
    "lol_quadrakill": {"short": ["Quadra kill with {c}", "Four down, one off a penta"],
                       "curious": ["One kill away from a penta"],
                       "voice": ["I got a quadra kill on {c}", "I took four of them with {c}", "I took four of them in a row"]},
    "lol_triplekill": {"short": ["Triple kill with {c}", "Triple kill, three down"],
                       "curious": ["How did I take all three?"],
                       "voice": ["I got a triple kill on {c}", "I took three of them at once"]},
    "lol_doublekill": {"short": ["Double kill with {c}", "Two at once, double kill"],
                       "curious": ["How did I get both of them?"],
                       "voice": ["I took two of them in one go"]},
    "lol_ace": {"short": ["ACE, their team is gone"],
                "curious": ["How did we wipe their team?"],
                "voice": ["We got the ace, nobody left"]},
    "lol_shutdown": {"short": ["Shutdown with {c}", "Shutdown, the bounty is mine"],
                     "curious": ["How did I take that bounty?"],
                     "voice": ["I took the bounty with {c}", "I took down their fed player"]},
    "lol_first_blood": {"short": ["First blood with {c}", "First blood of the game"],
                        "curious": ["How did first blood happen?"],
                        "voice": ["I got first blood with {c}", "I got first blood of the game"]},
    "lol_baron_steal": {"short": ["We stole Baron at the end"],
                        "curious": ["How did we steal this Baron?"],
                        "voice": ["We took Baron right out of their hands"]},
    "lol_dragon_steal": {"short": ["We stole the dragon at the end"],
                         "curious": ["How did we steal this dragon?"],
                         "voice": ["We took the dragon from their hands"]},
    "lol_baron": {"short": ["We took Baron this time"],
                  "curious": ["How did this Baron fight go?"],
                  "voice": ["We finally got Baron"]},
    "lol_victory": {"short": ["We won this game in the end"],
                    "curious": ["How did we win this game?"],
                    "voice": ["We finally won this one"]},
    "lol_defeat": {"short": ["This game slipped away"],
                   "curious": ["How did we lose this game?"],
                   "voice": ["We lost this one, not our day"]},
    "outplay": {"short": ["Clean outplay with {c}", "Clean outplay, one move"],
                "curious": ["How did I pull off this outplay?"],
                "voice": ["I outplayed them with {c}", "I outplayed them with one move"]},
    "solo_kill": {"short": ["Solo kill with {c}", "Solo kill, one on one"],
                  "curious": ["How did I win this 1v1?"],
                  "voice": ["I won the 1v1 on my own"]},
    "tower_dive": {"short": ["Tower dive, we went in"],
                   "curious": ["Was this tower dive worth it?"],
                   "voice": ["We dove under their tower"]},
    "baron_fight": {"short": ["We went in for Baron"],
                    "curious": ["How did this Baron fight end?"],
                    "voice": ["We all jumped in for Baron"]},
    "dragon_fight": {"short": ["We went in for the dragon"],
                     "curious": ["How did this dragon fight end?"],
                     "voice": ["We all jumped in for the dragon"]},
    "gank": {"short": ["Ganked out of nowhere"],
             "curious": ["Where did this gank come from?"],
             "voice": ["I never saw this gank coming"]},
    "argue": {"short": ["Arguing with my teammate"],
              "curious": ["How did this argument start?"],
              "voice": ["Things got loud with my team here"]},
    "fail": {"short": ["I died out of nowhere"],
             "curious": ["Where did that death come from?"],
             "voice": ["I have no idea how I died", "I have no idea how I died on {c}"]},
    "funny": {"short": ["The team lost it here"],
              "curious": ["Why did we laugh so hard here?"],
              "voice": ["We could not stop laughing"]},
    "skill": {"short": ["A clean move with {c}", "That was a clean move"],
              "curious": ["How did I pull this move off?"],
              "voice": ["I did not expect this move either"]},
    "exciting": {"short": ["The teamfight started fast"],
                 "curious": ["How did this teamfight end?"],
                 "voice": ["I was right in the middle of it"]},
    "emotional": {"short": ["This moment hit hard"],
                  "curious": ["Why did this one hurt so much?"],
                  "voice": ["I really did not see this coming"]},
    "rage": {"short": ["I lost my patience here"],
             "curious": ["Why does this game do this to me?"],
             "voice": ["This game got to me again"]},
    "other": {"short": ["A moment from the stream", "{c} moment from the game"],
              "curious": ["What exactly happened here?"],
              "voice": ["I had to clip this moment"]},
}

BANKS = {"tr": TR, "en": EN}

# the judge's English "what happens" -> a bank key (first match wins; after the detected events, before the moment)
WHAT_KEYS = [
    (r"\bbaron\b", "baron_fight"), (r"\b(dragon|drake)\b", "dragon_fight"), (r"\b(gank|ambush)", "gank"),
    (r"\b(argu|blam|complain|accus|insult|confront|yell)", "argue"),
    (r"\b(dies|died|death|killed by|gets killed|is killed)\b", "fail"), (r"\b(laugh|joke|funny)", "funny"),
]

# the player's own voice (first person) per language: a rough sign, used to keep the three shapes apart
VOICE = {
    "tr": r"(?:[dt][ıiuü][mk]|[dt][ıiuü]m|yorum|yoruz|[ıiuü]m\b)(?:\b|[,.!?])|\b(?:ben|biz|bana|bize|beni|bizi)\b",
    "en": r"\b(?:i|i'm|i've|me|my|we|we're|our|us)\b",
    "es": r"\b(?:yo|me|mi|nos|nosotros|nuestro)\b|(?:é|amos)\b", "pt": r"\b(?:eu|me|meu|minha|nós|nos)\b|(?:ei|amos)\b",
    "de": r"\b(?:ich|mich|mir|mein|wir|uns|unser)\b", "fr": r"\b(?:je|j'|moi|mon|ma|nous|on)\b",
    "hu": r"(?:tam|tem|tunk|tünk)\b|\b(?:én|mi|engem)\b", "ru": r"\b(?:я|мы|мне|меня|нас|мой|наш)\b",
    "pl": r"\b(?:ja|my|mnie|nas|mój)\b|(?:łem|łam|liśmy)\b", "ar": r"(?:ت|نا)\b", "zh": r"[我咱]", "ja": r"[俺僕私]",
}
CURIOUS = {
    "tr": r"\?$|\b(?:nasıl|neden|niye|nereden|ne zaman|doğru muydu)\b|kalmıştı$",
    "en": r"\?$|^(?:how|why|where|was|one kill away)\b",
}
ASK_MARK = re.compile(r"[?？؟]\s*$")
QUOTED = re.compile(r'^["“„«].+["”»][!?.]?$')


WEAK_KEYS = {"funny", "other"}  # what the built-in lines can only say in general words


def weak_moment(moment: str | None, what: str = "") -> bool:
    """The clip's bank line would be a general one (a laugh, "a moment from the stream"): a real line said wins there."""
    low = (what or "").lower()
    keys = [k for pat, k in WHAT_KEYS if re.search(pat, low)][:1] or [moment or "other"]
    return keys[0] in WEAK_KEYS or keys[0] not in TR


def length(text: str) -> int:
    """Characters of the title itself (no emoji, no hashtag)."""
    from . import profiles

    return len(profiles.core(text))


def curious(text: str, lang: str) -> bool:
    from . import profiles

    core = profiles.core(text)
    return bool(ASK_MARK.search(core) or re.search(CURIOUS.get(lang, r"\?$"), core.casefold()))


def voice(text: str, lang: str) -> bool:
    from . import profiles

    if QUOTED.match(profiles.core(text)):
        return True  # the player's own words, quoted from the clip
    return bool(re.search(VOICE.get(lang, r"$^"), profiles.core(text).casefold()))


def shape(text: str, lang: str) -> str:
    """short / curious / voice / other: what an option reads like (a short line may be in my voice too: is_shape)."""
    if curious(text, lang):
        return "curious"
    if length(text) <= SHORT_MAX:
        return "short"
    return "voice" if voice(text, lang) else "other"


def is_shape(text: str, lang: str, want: str) -> bool:
    if want == "curious":
        return curious(text, lang)
    if want == "short":
        return not curious(text, lang) and length(text) <= (12 if lang in NO_LENGTH else SHORT_MAX)
    if want == "voice":
        return not curious(text, lang) and voice(text, lang)
    return True


def fits(text: str) -> bool:
    return LEN_LO <= length(text) <= LEN_HI


def caps_words(text: str) -> list[str]:
    """Words written all in capitals that count as emphasis (game terms like KDA, ACE, 1v4 are free)."""
    from . import natural

    out = []
    for w in re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text or ""):
        letters = [ch for ch in w if ch.isalpha()]
        if len(letters) < 2 or not all(ch.isupper() for ch in letters):
            continue
        if w.casefold() in natural.ACRONYMS or w.casefold() in FREE_CAPS:
            continue
        out.append(w)
    return out


FREE_CAPS = {"ace", "kda", "mvp", "gg", "lol", "adc", "1v1", "1v2", "1v3", "1v4", "1v5", "2v2", "pov", "fps", "ff"}


NO_LENGTH = {"zh", "ja"}  # characters count differently there: a good title is 8-20 of them


def problems(text: str, lang: str, rules: dict | None = None) -> list[str]:
    """Why a title breaks the 1.2.122 form ([] = fine). rules: the creator's chosen ALL CAPS frees the capitals."""
    from . import natural, profiles

    errs = []
    if lang in NO_LENGTH:
        if not 4 <= length(text) <= LEN_HI:
            errs.append(f"4-{LEN_HI} characters")
    elif not fits(text):
        errs.append(f"{LEN_LO}-{LEN_HI} characters")
    if lang not in profiles.NO_CAPS and (rules or {}).get("case") != "upper" and len(caps_words(text)) > 1:
        errs.append("at most one word in capitals")
    if len(profiles.emojis(text)) > 1:
        errs.append("at most one emoji")
    if natural.MULTI_MARK.search(text or ""):
        errs.append('no "?!" and no "!!"')
    if len(re.findall(r"[!！]", text or "")) > 1:
        errs.append('at most one "!"')
    if natural.hype(text, lang):
        errs.append("cliché")
    return errs


def safe(facts: dict, moment: str | None, lang: str, champion: str | None = None, what: str = "",
         used=()) -> dict[str, list[str]]:
    """{shape: [titles]} from the clip's events (strongest first), then its moment; [] for a language without a
    1.2.122 bank (its locales bank is re-formed instead). A champion goes into {c}; a title with {c} is left out when
    no champion is known. used: the project's other titles (their wording goes last)."""
    from . import quality

    bank = BANKS.get(lang)
    if not bank:
        return {s: [] for s in SHAPES}
    name = quality.own_name(facts or {}) or champion or ""  # never a name only heard in the clip
    order = list(quality.EVENT_TITLES_TR)
    keys = sorted(quality.event_keys(facts or {}), key=lambda k: order.index(k) if k in order else 99)
    low = (what or "").lower()
    keys += [k for pat, k in WHAT_KEYS if re.search(pat, low)][:1]
    keys += [moment or "other", "other"]
    used_keys = [quality._core_key(u) for u in used or () if u]
    seed = int(hashlib.sha1(f"{what}|{moment}|{name}|{len(used_keys)}".encode()).hexdigest(), 16)
    out: dict[str, list[str]] = {s: [] for s in SHAPES}
    for k in dict.fromkeys(keys):
        for s in SHAPES:
            items = []
            for t in (bank.get(k) or {}).get(s, []):
                if "{c}" in t:
                    if not name:
                        continue
                    t = t.replace("{c}", name)
                items.append(t)
            # the champion first (named titles before the plain ones), the rest turned per clip
            named = [t for t in items if name and t.startswith(name)]
            plain = [t for t in items if t not in named]
            if plain:
                r = seed % len(plain)
                plain = plain[r:] + plain[:r]
            for t in named + plain:
                ck = quality._core_key(t)
                if t not in out[s] and not any(ck and ck in u for u in used_keys):
                    out[s].append(t)
            for t in named + plain:  # wording another clip already has: last, never gone
                if t not in out[s]:
                    out[s].append(t)
    return out

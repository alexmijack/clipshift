"""1.2.84 title quality: the gates every clip title / description passes, and the safe fallback.

Root causes in 1.2.83 (measured on the owner's Viktor / ADC Cassi / Camille projects):
  * quotes from Whisper's misheard Turkish game audio ("DİKA SİZLİĞİMİ ÖLDÜM", "GELSEN ARDA"): any
    transcript line could be quoted, whatever Whisper's own confidence in its words was;
  * a censored word hid a whole quote from the word checks ('"ZAYR* ZAYR* ZAYR*" DEDİ...': the checks
    skip "*" words, so a title made only of them passed every check);
  * "titles again" refilled the list with the OLD titles when fewer than 4 new ones passed;
  * the word check was a frequency list (wordfreq) that also knows names and typos.

The gates (all deterministic, tested in test_title_quality.py):
  * reliable_lines(): the only lines a title may quote. Whisper's word probabilities must be high
    (mean >= 0.80, every word >= 0.50), 2-8 words, no swear, no stutter ("zayrı zayrı"), every word
    in the Turkish dictionary, at least two real (non-filler) words.
  * problems(): every title word is in the Turkish dictionary (hunspell-tr, trdict.py), a game term
    (champion / item names, KILL, PENTA, ACE...) or the user's own caption words (Settings ->
    "Caption words"); no censored word anywhere; every quote is one of the reliable lines.
  * safe_titles(): event titles from the game detection + the clip's moment type ("VIKTOR İLE
    PENTAKILL ATTIM!"), used when 3 rounds of the AI give nothing that passes.
  * clip_hashtags(): 3-5 hashtags of THIS clip (game, champion, event), no generic set.
"""

from __future__ import annotations

import hashlib
import re

from . import trdict

MAX_TITLE_WORDS = 7  # 1.2.109 retention: 4-7 words read at a glance; longer ones lose viewers
MAX_COVER_WORDS = 4  # the cover text is a thumbnail punchline, never a sentence
MEAN_PROB = 0.80
MIN_PROB = 0.50
QUOTE_MIN_WORDS, QUOTE_MAX_WORDS = 2, 8

# short forms Turkish players write in titles (the banks list the long ones: PENTAKILL, QUADRA...)
GAME_SHORT = ["penta", "quadra", "triple", "double", "kill", "ace", "gank", "ulti", "combo", "kombo", "skin", "elo",
              "rank", "ranked", "sup", "support", "jungle", "mid", "top", "bot", "adc", "lol", "baron", "ejder",
              "nexus", "inhib", "shutdown", "outplay", "carry", "feed", "tilt", "troll", "flash", "smite", "stack",
              "dive", "farm", "minyon", "kule", "pre", "duo", "solo", "first", "blood", "steal", "victory", "defeat"]

# spoken fillers: real words, but a "quote" made only of them says nothing
FILLERS = {
    "aha", "oha", "lan", "ulan", "len", "ya", "yaa", "abi", "abii", "kanka", "bak", "hadi", "he", "hee", "ha",
    "haa", "evet", "hayır", "tamam", "aynen", "of", "off", "vay", "wow", "ay", "oğlum", "olum", "be", "ah", "eh",
    "hm", "ee", "yok", "var", "şey", "bi", "bir", "ne", "bu", "şu", "o", "da", "de", "mi", "mı", "mu", "mü", "ki",
    "ve", "allah", "lanet", "hayda", "yav", "işte", "falan", "filan", "kankam", "abicim", "hocam",
}
# Whisper's spellings of Turkish swears / slurs ("amana" = amına, "anana" = anana): never quoted
QUOTE_BLOCK = re.compile(r"^(?:amana|anana|amına|amina|anan[ıi]|sik\w*|s[ıi]k[ıi]y\w*|orospu\w*|pi[çc]|g[öo]t\w*|"
                         r"zenci\w*|yarra\w*|amc[ıi]k\w*|kahpe\w*|amk|aq|amq|ibne\w*|puşt\w*|gavat\w*)$")
# ethnic / religious words: never in a title or description, quoted or not ("ARAP DEDİM DİYE Mİ?")
ETHNIC = re.compile(r"(?<![^\W\d_])(?:arap|kürt|kurt|ermeni|yahudi|çingene|cingene|suriyeli|afgan|rum|zenci|"
                    r"gavur|türk|turk|laz|siyahi)(?:\w*)(?![^\W\d_])")
ETHNIC_OK = {"kurtar", "kurtardı", "kurtardım", "kurtardın", "kurtarırdın", "kurtarmak", "kurtardık", "kurtul",
             "kurtuldum", "kurtuldu", "rumuz", "lazım", "lazer", "turkuaz", "turnuva", "türkçe", "türkiye"}
GENERIC_TAGS = {"#gameplay", "#gaming", "#fail", "#failmoments", "#komikanlar", "#komikoyunanları", "#gamingtr",
                "#shortstr", "#gamingshorts", "#efsaneanlar", "#funnymoments", "#gamingmemes",
                "#gamingmoments", "#turkishgaming", "#duygusal", "#shorts", "#gaminghumor", "#gamingreactions",
                "#turkishstream",
                "#нарезки", "#смешныемоменты", "#геймплей", "#приколы"}


def fold(word: str) -> str:
    """Lowercase for name / term lists: Turkish and English capitals match ("VIKTOR" == "Viktor")."""
    return trdict.tr_lower(word).replace("ı", "i").replace("’", "'")


def allowed_words(*sources) -> set[str]:
    """Folded words from names / terms / phrases (any iterable of strings, sets of words...)."""
    out: set[str] = set()
    for src in sources:
        for item in src or ():
            for w in re.findall(r"[^\W\d_]+", str(item)):
                out.add(fold(w))
    return out


def project_allowed(gid: str | None, lang: str, bank: dict | None = None, extra=()) -> set[str]:
    """The game's terms (bank names, key words, event words, the game profile's terms, champions)
    + the user's caption words (all lists) + the gaming words of the app (KILL, ULTİ...)."""
    from .. import vocab
    from . import banks, style

    b = bank if bank is not None else banks.get(gid)
    ev = b.get("events") or {}
    words = [t for t, _k in banks.all_terms(b)] + list(b.get("keywords") or []) + list(b.get("aliases") or [])
    words += [b.get("name") or "", b.get("short") or ""]
    words += [str(e.get("word") or "") + " " + str(e.get("label") or "") + " " + " ".join(e.get("say") or [])
              for e in ev.values()]
    words += GAME_SHORT
    words += style.keep_terms() + style.GAMER_TERMS
    vgid = vocab.project_game_id(gid) if hasattr(vocab, "project_game_id") else gid
    try:
        words += vocab.game_terms(vgid, lang)
    except Exception:  # noqa: BLE001 - an unknown game: no extra terms
        pass
    for lst in vocab.user_lists().values():
        words += lst
    return allowed_words(words, extra)


COMMON_ZIPF = 3.0  # a word form this common in wordfreq is real Turkish even when hunspell-tr misses it


def _known(word: str, lang: str, allowed: set[str]) -> bool:
    """hunspell-tr, or a common word form of wordfreq (hunspell-tr's suffix lists miss forms like
    "özgüveni"); spoken / misheard forms ("noldu", "diyereksin") never count."""
    from . import lexicon

    if len(word) <= 1 or fold(word) in allowed:
        return True
    if lang == "tr" and trdict.available():
        low = trdict.tr_lower(word)
        if any(fold(low[:i]) in allowed and trdict.is_suffix(low[i:]) for i in range(3, len(low) - 1)):
            return True  # a game term / name + a Turkish suffix ("ULTİYİ", "PENTAYA")
        if any(r.search(low) for r in lexicon.TR_BROKEN) and not trdict.known(word):
            return False  # "noldu", "taşıyom": spoken forms, however common in chat
        return (trdict.known(word) or (word.isascii() and trdict.known(word.lower()))
                or lexicon.zipf(low, lang) >= COMMON_ZIPF)

    return lexicon.is_known(word, lang, {lexicon.lower(a, lang) for a in allowed})


def unknown_words(text: str, lang: str, allowed: set[str]) -> list[str]:
    """Words that are in neither the dictionary, the game terms nor the caption words."""
    out: list[str] = []
    for w in trdict.words(text):
        if not _known(w, lang, allowed) and w not in out:
            out.append(w)
    return out


CENSORED_RE = re.compile(r"[^\W\d_]*\*+[^\W\d_]*\**")


def censored_words(text: str) -> list[str]:
    return [m.group(0) for m in CENSORED_RE.finditer(text or "") if re.search(r"[^\W\d_]", m.group(0))]


QUOTE_ANY = re.compile(r'"([^"]{2,120})"')


def quotes(text: str) -> list[str]:
    t = (text or "").replace("“", '"').replace("”", '"').replace("„", '"')
    return [q.strip() for q in QUOTE_ANY.findall(t)]


# ------------------------------------------------------------------ reliable lines


def _clean_word(w: str) -> str:
    return w.strip().strip(".,!?…;:\"'()-").strip()


def reliable_lines(transcript: dict, start: float, end: float, lang: str, allowed: set[str] | frozenset[str] = frozenset(),
                   pad: float = 1.0) -> list[str]:
    """Spoken lines of the clip a title may quote (see the module doc). A transcript without word
    probabilities (older transcripts, other engines) gives none: no quote titles then."""
    from ..analyze import has_profanity
    from . import lexicon, style

    lines: list[list[dict]] = []
    cur: list[dict] = []
    last_end = None
    for seg in transcript.get("segments") or []:
        if seg.get("end", 0) < start - pad or seg.get("start", 0) > end + pad:
            continue
        for w in seg.get("words") or []:
            ws, we = float(w.get("start") or 0), float(w.get("end") or 0)
            if we < start - pad or ws > end + pad:
                continue
            if cur and last_end is not None and ws - last_end > 1.2:
                lines.append(cur)
                cur = []
            cur.append(w)
            last_end = we
            if str(w.get("word") or "").strip().endswith((".", "!", "?", "…")):
                lines.append(cur)
                cur = []
        if cur:  # a segment end closes the line too
            lines.append(cur)
            cur = []
    out: list[tuple[float, str]] = []
    ok_words = set(allowed)
    for ln in lines:
        toks = [(_clean_word(str(w.get("word") or "")), w.get("probability")) for w in ln]
        toks = [(t, p) for t, p in toks if t]
        if not QUOTE_MIN_WORDS <= len(toks) <= QUOTE_MAX_WORDS:
            continue
        probs = [p for _t, p in toks if isinstance(p, (int, float))]
        if len(probs) != len(toks):
            continue  # no word probabilities: never quote
        mean = sum(probs) / len(probs)
        if mean < MEAN_PROB or min(probs) < MIN_PROB:
            continue
        text = " ".join(t for t, _p in toks)
        low = [fold(t) for t, _p in toks]
        if (has_profanity(text) or any(style.is_swear(t, lang) or style._blocked(t, lang) for t, _p in toks)
                or any(QUOTE_BLOCK.match(w) for w in low)):
            continue
        first = str(ln[0].get("word") or "").strip()
        if not first[:1].isupper():
            continue  # starts mid-sentence ("ediyorum şirketin oyunu ya")
        if any(a == b for a, b in zip(low, low[1:])) or len(set(low)) < 0.75 * len(low):
            continue  # "zayrı zayrı", "bak bak bak"
        if unknown_words(text, lang, ok_words) or (lang == "tr" and lexicon.broken_words(text, lang, ok_words)):
            continue
        real = [w for w in low if w not in FILLERS and len(w) >= 3]
        if len(real) < 2:
            continue
        raw = " ".join(str(w.get("word") or "").strip() for w in ln).strip(" -\"'")
        out.append((mean, raw))
    out.sort(key=lambda x: -x[0])
    return list(dict.fromkeys(r for _m, r in out))[:8]


def doubtful_words(transcript: dict, start: float, end: float, pad: float = 1.0) -> set[str]:
    """Folded words Whisper heard only unclearly in this clip (best probability < 0.6): a title that
    uses them unquoted ("GELSEN ARDA!") repeats a mishearing."""
    best: dict[str, float] = {}
    for seg in transcript.get("segments") or []:
        if seg.get("end", 0) < start - pad or seg.get("start", 0) > end + pad:
            continue
        for w in seg.get("words") or []:
            p = w.get("probability")
            t = fold(_clean_word(str(w.get("word") or "")))
            if t and isinstance(p, (int, float)):
                best[t] = max(best.get(t, 0.0), float(p))
    return {w for w, p in best.items() if p < 0.6 and len(w) >= 3}


def quote_ok(quote: str, reliable: list[str]) -> bool:
    from . import style

    if "*" in quote:
        return False
    return any(style.quote_in_transcript(quote, line) for line in reliable)


# ------------------------------------------------------------------ the gate


def cover_words(text: str, n: int = MAX_COVER_WORDS) -> str:
    """The first n words of a cover text: the thumbnail punchline, never a sentence."""
    return " ".join(str(text or "").split()[:n])


def problems(text: str, *, lang: str, allowed: set[str], reliable: list[str] | None, kind: str = "title",
             doubtful: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """What breaks the 1.2.84 rules in a title (or description, kind="description"). [] = fine.
    reliable=None: quotes are not checked (no transcript at hand)."""
    errs: list[str] = []
    if kind == "title":
        from . import style

        body = style.strip_emojis(style.split_title(re.sub(r"\s*#\w+", "", text))[0])
        n = len(re.findall(r"[^\W_]+(?:['’][^\W_]+)?", body))
        if n > MAX_TITLE_WORDS:
            errs.append(f"too long ({n} words): one short, clear sentence of at most {MAX_TITLE_WORDS} words")
        # 1.2.84: a name + apostrophe + suffix ("AHRI'Yİ", "VIKTOR'DAN", "PENTA'SI") was wrong in most of the small
        # model's titles (vowel harmony, wrong case) and the editor could not tell; the safe titles say "AHRI İLE".
        # Quotes keep their words (only clearly heard lines are quoted); numbers ("4'TE 4") are fine.
        unquoted = QUOTE_ANY.sub(" ", body.replace("“", '"').replace("”", '"'))
        apos = re.findall(r"(?<![\w'’])[^\W\d_]+['’][^\W\d_]+", unquoted) if lang == "tr" else []
        if apos:
            errs.append(f"no name with an apostrophe suffix ({apos[0]}): write the name alone, e.g. "
                        "\"AHRI İLE ...\", \"VIKTOR BENİ ...\"")
    eth = [m.group(0) for m in ETHNIC.finditer(fold(re.sub(r"#\w+", " ", text)))
           if not any(m.group(0).startswith(fold(ok)) for ok in ETHNIC_OK)]
    if eth:
        errs.append(f"no words about ethnicity or religion ({eth[0]}): say what happened in the game")
    cens = censored_words(text)
    if cens:
        errs.append(f"no censored words ({', '.join(cens[:2])}): leave the swear out and say what happened"
                    if kind == "title" else f"no censored words in the {kind} ({', '.join(cens[:2])})")
    if reliable is not None:
        bad = [q for q in quotes(text) if not quote_ok(q, reliable)]
        if bad:
            errs.append(f'the quote "{bad[0]}" was not clearly heard: write it without a quote, tell what happened'
                        if reliable else
                        f'no quotes for this clip ("{bad[0]}"): no line was clearly heard; tell what happened')
    from . import locales

    if locales.wrong_language(text, lang, allowed):  # 1.2.99: never English (or another script) by mistake
        from ..languages import get as _lang

        name = (_lang(lang).english_name if _lang(lang) else lang)
        errs.append(f"not written in {name}: write it in {name} only")
        return errs  # the dictionary would only repeat it word by word
    unk = unknown_words(re.sub(r"#\w+", " ", text), lang, allowed)
    if doubtful and not unk:
        from . import lexicon

        unclear = [w for w in trdict.words(text) if fold(w) in doubtful and fold(w) not in allowed
                   and lexicon.zipf(trdict.tr_lower(w), lang) < 5.0]  # not "bu", "ne", "çok"
        if unclear:
            errs.append(f"words Whisper did not hear clearly ({', '.join(unclear[:3])}): leave them out")
    if unk:
        errs.append(f"words that are not standard {lang.upper()} words, game terms or caption words: "
                    + ", ".join(unk[:4]))
    return errs


# ------------------------------------------------------------------ events and safe titles

# 1.2.84 safe titles = a HEAD (the event / moment, first person) + sometimes a TAIL (the reaction or the
# result), all written by hand in correct Turkish and checked by test_title_gate.py; {c} = the champion /
# agent, used only when there is one. A project never gets the same head or tail twice while unused ones
# are left (safe_titles(used=...)), so ten clips of one stream don't all read "BİR ANDA ÖLDÜM!".
# (event key -> heads; the dict order is the strength order: penta before baron before victory)
EVENT_TITLES_TR = {
    "lol_pentakill": ["{c} İLE PENTAKILL ATTIM!", "BEŞİNİ DE TEK BAŞIMA İNDİRDİM!", "{c} İLE BEŞTE BEŞ!",
                      "PENTAKILL GELDİ!", "{c} İLE RAKİP TAKIMI SİLDİM!", "BU PENTAKILL ÇOK TEMİZ!"],
    "lol_quadrakill": ["{c} İLE QUADRA KILL ALDIM!", "PENTAYA BİR KİŞİ KALDI!", "DÖRTTE DÖRT ATTIM!",
                       "{c} İLE DÖRT KİŞİYİ İNDİRDİM!"],
    "lol_triplekill": ["{c} İLE TRIPLE KILL ALDIM!", "ÜÇÜNÜ DE İNDİRDİM!", "ÜÇTE ÜÇ ATTIM!",
                       "{c} İLE ÜÇ KİŞİYİ TEMİZLEDİM!"],
    "lol_doublekill": ["{c} İLE DOUBLE KILL ALDIM!", "İKİSİNİ BİRDEN İNDİRDİM!", "İKİ KİŞİYİ TEK SEFERDE ALDIM!"],
    "lol_ace": ["ACE! RAKİP TAKIMI TEMİZLEDİK!", "HARİTADA KİMSE KALMADI!", "ACE ATTIK!", "RAKİP TAKIM SİLİNDİ!"],
    "lol_shutdown": ["SHUTDOWN! ÖDÜLLÜ RAKİBİ İNDİRDİM!", "{c} İLE SHUTDOWN ALDIM!", "ÖDÜLÜ BEN TOPLADIM!"],
    "lol_first_blood": ["İLK KAN BENDEN!", "{c} İLE İLK KANI ALDIM!", "MAÇIN İLK KANI BİZDEN!"],
    "lol_baron_steal": ["BARONU ÇALDIK!", "BARONU ELLERİNDEN ALDIK!", "SON ANDA BARONU KAPTIK!"],
    "lol_dragon_steal": ["EJDERİ ÇALDIK!", "EJDERİ ELLERİNDEN ALDIK!", "SON ANDA EJDERİ KAPTIK!"],
    "lol_baron": ["BARONU ALDIK!", "BARON BİZİM OLDU!", "BARON SAVAŞINI KAZANDIK!"],
    "lol_victory": ["MAÇI KAZANDIK!", "ZAFER BİZİM!", "BU MAÇI ALDIK!"],
    "lol_defeat": ["MAÇI KAYBETTİK!", "BU MAÇ ELİMİZDEN KAYDI!", "MAÇ BİTTİ, KAYBETTİK!"],
    "outplay": ["{c} İLE OUTPLAY!", "RAKİBİ OUTPLAY ETTİM!", "BU OUTPLAY ÇOK TEMİZ!"],
    "solo_kill": ["{c} İLE SOLO KILL!", "SOLO KILL ALDIM!", "BİRE BİRDE RAKİBİ İNDİRDİM!"],
    "tower_dive": ["KULE ALTINA DALDIK!", "KULE ALTINDA SAVAŞTIK!", "KULEYE RAĞMEN İNDİRDİM!"],
}
EVENT_SENTENCE_TR = {
    "lol_pentakill": "Pentakill attım.", "lol_quadrakill": "Quadra kill aldım.", "lol_triplekill": "Triple kill aldım.",
    "lol_doublekill": "Double kill aldım.", "lol_ace": "Rakip takımı temizledik.", "lol_shutdown": "Shutdown aldım.",
    "lol_first_blood": "İlk kanı aldım.", "lol_baron_steal": "Baronu çaldık.", "lol_dragon_steal": "Ejderi çaldık.",
    "lol_baron": "Baronu aldık.", "lol_victory": "Maçı kazandık.", "lol_defeat": "Maçı kaybettik.",
    "outplay": "Rakibi outplay ettim.", "solo_kill": "Solo kill aldım.", "tower_dive": "Kule altına daldık.",
}
MOMENT_TITLES_TR = {
    "fail": ["BİR ANDA ÖLDÜM!", "NASIL ÖLDÜĞÜMÜ ANLAMADIM!", "BU ÖLÜMÜ HAK ETMEDİM!", "{c} İLE BÖYLE ÖLÜM OLMAZ!",
             "TEK HATAYLA ÖLDÜM!", "NEREDEN GELDİ BU?!"],
    "funny": ["BU ANA GÜLMEKTEN ÖLDÜK!", "EKİP BU ANDA KOPTU!", "BUNU GÖRÜNCE GÜLMEDEN DURAMADIK!",
              "{c} İLE KOMİK BİR AN!", "BU NE BÖYLE?!"],
    "skill": ["{c} İLE EFSANE HAMLE!", "BU HAMLEYİ BEN DE BEKLEMİYORDUM!", "TEMİZ BİR HAMLE YAPTIM!",
              "{c} İLE ŞOV ZAMANI!", "RAKİBİ ŞAŞIRTTIM!"],
    "exciting": ["SAVAŞ BİR ANDA BAŞLADI!", "{c} İLE KAOSUN ORTASINDAYIM!", "BU KAVGA ÇOK SERT GEÇTİ!",
                 "TAKIM SAVAŞINA DALDIK!", "TAKIM SAVAŞINA GİRDİK!"],
    "emotional": ["BU AN ÇOK AĞIR GELDİ!", "EKİPLE BÜYÜK TARTIŞMA!", "SABRIM TAŞTI!", "BUNU BEKLEMİYORDUM!",
                  "BU BENİ BİTİRDİ!", "MORALİM BOZULDU!"],
    "rage": ["SABRIM TAŞTI!", "BU OYUN BENİ ÇILDIRTTI!", "SİNİRİMİ TUTAMADIM!", "{c} İLE SİNİR KRİZİ!"],
    "other": ["{c} İLE MAÇTAN BİR AN!", "YAYINDAN BİR AN!", "MAÇIN EN HAREKETLİ ANI!", "{c} İLE MAÇIN ORTASINDA!"],
}
# tails: the reaction / result after a head ("VIKTOR İLE PENTAKILL ATTIM! EKİP ŞOKTA!"); "good" only after a
# detected kill / objective / win (a tail never claims what the game detection did not see), "bad" after a death
# / defeat, "fun" after a funny moment, "neutral" otherwise, "win" when the match is won
TAILS_TR = {
    "good": ["KİMSE KAÇAMADI!", "RAKİPLER NE OLDUĞUNU ANLAMADI!", "EKİP BAĞIRDI!", "TEMİZ OLDU!",
             "BU SEFER TUTTU!", "ELİM TİTREDİ!", "SONUNDA OLDU!", "BU HAMLE TUTTU!"],
    "bad": ["NE OLDUĞUNU ANLAMADIM!", "BUNU HAK ETMEDİM!", "BU NASIL OLDU?!", "İNANAMIYORUM!",
            "KİMSE YARDIMA GELMEDİ!", "HER ŞEY BİR ANDA OLDU!", "BUNA NE DEMELİ?!", "YİNE Mİ BEN?!"],
    "neutral": ["BU NASIL OLDU?!", "HER ŞEY BİR ANDA OLDU!", "PLAN BU DEĞİLDİ!", "BUNU HİÇ BEKLEMİYORDUM!",
                "BEN BİLE ŞAŞIRDIM!"],
    "fun": ["EKİP GÜLMEKTEN ÖLDÜ!", "GÜLMEKTEN DURAMADIK!", "KİMSE CİDDİ DEĞİL!", "YİNE BİZ YANİ!",
            "KANKA NE YAPIYORSUN?!", "BÖYLE DE OLMAZ Kİ!"],
    "win": ["MAÇI DA KAZANDIK!", "VE MAÇ BİZİM!"],
}
# the channel's own title words (My style template "title_words") -> a correct tail that uses them
STYLE_TAILS_TR = {"MAHVETTİK": "RAKİPLERİ MAHVETTİK!", "DOMİNE ETTİK": "MAÇI DOMİNE ETTİK!",
                  "PATLATTIK": "RAKİBİ PATLATTIK!", "EFSANE": "BU HAMLE ÇOK İYİYDİ!",
                  "DARMADAĞIN": "RAKİPLERİ DARMADAĞIN ETTİK!"}
GOOD_EVENTS = {"lol_pentakill", "lol_quadrakill", "lol_triplekill", "lol_doublekill", "lol_ace", "lol_shutdown",
               "lol_first_blood", "lol_baron_steal", "lol_dragon_steal", "lol_baron", "lol_victory", "outplay",
               "solo_kill", "tower_dive"}
# the judge's English "what happens" -> a plain Turkish title (first match wins; {c} = champion)
WHAT_TITLES_TR = [
    (r"\bbaron\b.*\b(fail|lost|miss|couldn|steal(?:s)? it|stolen by|enemy)", ["BARONU ALAMADIK!", "BARON ELİMİZDEN GİTTİ!"]),
    (r"\b(steal|stole)\b.*\bbaron\b|\bbaron\b.*\b(steal|stole)\b", ["BARONU ÇALDIK!"]),
    (r"\bbaron\b", ["BARON İÇİN SAVAŞTIK!", "BARONUN BAŞINDA SAVAŞ!"]),
    (r"\b(dragon|drake)\b", ["EJDER İÇİN SAVAŞTIK!"]),
    (r"\b(tower|turret)\b", ["KULE BENİ VURDU!", "KULE ALTINDA KAOS!"]),
    (r"\bpenta", ["{c} İLE PENTAKILL ATTIM!"]),
    (r"\b(gank|ambush)", ["GANK YEDİK!", "PUSUYA DÜŞTÜK!"]),
    (r"\b(teammate|team ?mate|ally|friend)\b.*\b(argu|blam|complain|accus|mock|insult|confront|yell)", ["TAKIM ARKADAŞIMLA TARTIŞTIK!", "EKİPLE KAPIŞTIK!"]),
    (r"\b(argu|blam|complain|accus|insult|confront)", ["TAKIMDA SES YÜKSELDİ!", "EKİPLE KAPIŞTIK!"]),
    (r"\b(dies|died|death|killed by|gets killed|is killed)\b", ["BİR ANDA ÖLDÜM!", "NASIL ÖLDÜĞÜMÜ ANLAMADIM!"]),
    (r"\b(kill|kills|killed|first blood)\b", ["{c} İLE RAKİBİ İNDİRDİM!", "RAKİBİ İNDİRDİM!"]),
    (r"\b(win|wins|won|victory)\b", ["MAÇI KAZANDIK!"]),
    (r"\b(lose|lost|defeat)\b", ["MAÇI KAYBETTİK!"]),
    (r"\b(laugh|joke|funny)", ["BU ANA GÜLMEKTEN ÖLDÜK!"]),
    (r"\b(bug|glitch)", ["OYUN BUG'A GİRDİ!"]),
]
EVENT_TITLES_EN = {  # 1.2.89: every LoL event (the match data says exactly what happened)
    "lol_pentakill": ["PENTAKILL WITH {c}!", "PENTAKILL! I TOOK ALL FIVE!", "ALL FIVE DOWN!"],
    "lol_quadrakill": ["QUADRA KILL WITH {c}!", "ONE KILL AWAY FROM A PENTA!", "FOUR DOWN IN SECONDS!"],
    "lol_triplekill": ["TRIPLE KILL WITH {c}!", "THREE DOWN IN SECONDS!", "TRIPLE KILL!"],
    "lol_doublekill": ["DOUBLE KILL WITH {c}!", "TWO AT ONCE!", "DOUBLE KILL!"],
    "lol_ace": ["ACE! TEAM WIPED!", "THEIR WHOLE TEAM IS GONE!", "WE GOT THE ACE!"],
    "lol_shutdown": ["SHUTDOWN WITH {c}!", "I TOOK THE BOUNTY!"],
    "lol_first_blood": ["FIRST BLOOD WITH {c}!", "FIRST BLOOD IS MINE!"],
    "lol_baron_steal": ["WE STOLE BARON!", "BARON STEAL!", "STOLEN AT THE LAST SECOND!"],
    "lol_dragon_steal": ["WE STOLE THE DRAGON!", "DRAGON STEAL!"],
    "lol_baron": ["WE TOOK BARON!", "BARON IS OURS!"],
    "lol_victory": ["WE WON THE GAME!", "VICTORY!"],
    "lol_defeat": ["WE LOST THE GAME!"],
}
MOMENT_TITLES_EN = {
    "fail": ["I DIED OUT OF NOWHERE!", "HOW DID I DIE THERE?!"], "funny": ["WE COULD NOT STOP LAUGHING!", "THIS IS TOO FUNNY!"],
    "skill": ["WHAT A PLAY!", "{c} OUTPLAY!", "CLEAN PLAY!"], "exciting": ["THE FIGHT EXPLODED!", "TOTAL CHAOS!"],
    "other": ["Clip from today's stream", "This round went my way", "Saved this one from the stream", "One of today's better moments"],
}
def _upper(text: str, lang: str) -> str:
    from . import lexicon

    return "".join(lexicon.upper_char(ch, lang) for ch in text)


def main_name(facts: dict) -> str | None:
    from .mytemplate import NAME_KINDS

    for t in facts.get("terms") or []:
        if t.get("kind") in NAME_KINDS:
            return t["term"]
    return None


def own_name(facts: dict) -> str | None:
    """1.2.122: the player's own champion / agent: a name from the game's own events only, never one that was just
    heard in the clip ("Gragas bağırdı" is somebody else; "Gragas ile ..." would claim the player plays him)."""
    from .mytemplate import NAME_KINDS

    for t in facts.get("terms") or []:
        if isinstance(t, dict) and t.get("kind") in NAME_KINDS and t.get("src") == "game":
            return t["term"]
    return None


def champion_in(text: str, gid: str | None) -> str | None:
    """The first champion / agent / operator of the game named in `text` (the project title), for an
    event title when the clip itself names none ("viktor penta" -> "Viktor")."""
    from . import banks
    from .mytemplate import NAME_KINDS

    if not text or not gid:
        return None
    low = fold(text)
    best = None
    for term, kind in banks.all_terms(banks.get(gid)):
        if kind in NAME_KINDS and len(term) >= 3:
            m = re.search(r"(?<!\w)" + re.escape(fold(term)) + r"(?!\w)", low)
            if not m:  # a nickname from the start of the name ("cassi" -> Cassiopeia)
                m = next((w for w in re.finditer(r"\w{5,}", low) if fold(term).startswith(w.group(0))), None)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), term)
    return best[1] if best else None


def event_keys(facts: dict) -> list[str]:
    return [str(e.get("key") or "") for e in facts.get("events") or [] if e.get("key")]


def _core_key(text: str) -> str:
    """Letters only, folded: "BARONU ÇALDIK! 🔥" and "Baronu çaldık" are the same title part."""
    return re.sub(r"[^\w]", "", fold(text))


def _stems(text: str) -> set[str]:
    return {fold(w)[:3] for w in re.findall(r"[^\W\d_]{3,}", text)}


def tail_kind(facts: dict, moment: str | None) -> str:
    keys = set(event_keys(facts))
    if keys & GOOD_EVENTS:
        return "good"
    if "lol_defeat" in keys or moment in ("fail", "rage", "emotional"):
        return "bad"
    if moment == "funny":
        return "fun"
    return "neutral"


def safe_titles(facts: dict, moment: str | None, lang: str, n: int = 3, what: str = "",
                champion: str | None = None, used=(), style_words=()) -> list[str]:
    """Title cores (no emojis / #Shorts) from the detected events, the judge's "what happens" and the
    clip's moment type only: always correct Turkish, never a quote. Strongest event first.
    champion: the project's champion when the clip itself names none.
    used: titles this project already has (other clips): a head or tail found in them comes last, so
    the clips of one stream get different titles. style_words: the channel's title words (My style
    template), which add tails in the channel's own words ("MAÇI DOMİNE ETTİK!")."""
    name = main_name(facts) or champion
    cname = (name.upper() if name.isascii() else _upper(name, lang)) if name else ""  # VIKTOR, not VİKTOR
    from . import locales

    if lang == "tr":
        ev_map, mo_map = EVENT_TITLES_TR, MOMENT_TITLES_TR
    elif locales.events(lang):  # 1.2.99: every content language has its own (never English for es / ja / ...)
        ev_map, mo_map = locales.events(lang), locales.moments(lang)
    else:
        ev_map, mo_map = EVENT_TITLES_EN, MOMENT_TITLES_EN
    pool: list[str] = []
    order = list(EVENT_TITLES_TR)  # the dict order is the strength order (penta before baron before victory)
    for k in sorted(event_keys(facts), key=lambda k: order.index(k) if k in order else 99):
        pool += ev_map.get(k, [])
    if lang == "tr" and what:
        low = what.lower()
        for pat, titles in WHAT_TITLES_TR:
            if re.search(pat, low):
                r = int(hashlib.sha1(f"{what}|{len(used or ())}".encode()).hexdigest(), 16) % len(titles)
                pool += titles[r:] + titles[:r]
                break
    pool += mo_map.get(moment or "", []) + mo_map.get("other", [])
    heads: list[str] = []
    for t in pool:
        if "{c}" in t:
            if not cname:
                continue
            t = t.replace("{c}", cname)
        if t not in heads:
            heads.append(t)
    used_keys = [_core_key(u) for u in used or () if u]

    def is_used(part: str) -> bool:
        k = _core_key(part)
        return bool(k) and any(k in u for u in used_keys)

    fresh = [h for h in heads if not is_used(h)]
    combos: list[str] = []
    if lang == "tr":
        kind = tail_kind(facts, moment)
        tails = list(TAILS_TR.get(kind, []))
        if kind == "good":
            tails += [STYLE_TAILS_TR[w] for w in (str(x).upper() for x in style_words or ()) if w in STYLE_TAILS_TR]
            if "lol_victory" in event_keys(facts):
                tails = TAILS_TR["win"] + tails
        tails = list(dict.fromkeys(tails))
        tails = [t for t in tails if not is_used(t)] + [t for t in tails if is_used(t)]
        # 1.2.104: the first tail is drawn per clip (not always the list's first one): the same tail on every
        # clip of every stream ("ORTALIĞI PATLATTIK!") was a clear template tell in the blind test
        sad = set(MOMENT_TITLES_TR["emotional"] + MOMENT_TITLES_TR["rage"] + MOMENT_TITLES_TR["fail"])
        ti = int(hashlib.sha1(f"{what}|{moment}|{cname}|{len(used_keys)}".encode()).hexdigest(), 16) % max(1, len(tails))
        for h in fresh + [h for h in heads if h not in fresh]:
            for _ in range(len(tails)):
                tail = tails[ti % len(tails)] if tails else ""
                ti += 1
                if kind == "good" and h in sad:
                    break  # "BU AN ÇOK AĞIR GELDİ! BU SEFER TUTTU!" contradicts itself: a sad head stays alone
                if not tail or _stems(tail) & _stems(h):
                    continue  # "MAÇI KAZANDIK! MAÇI DA KAZANDIK!"
                combo = f"{h} {tail}"
                if len(re.findall(r"[^\W_]+", combo)) <= MAX_TITLE_WORDS:
                    combos.append(combo)
                    break
    # the shape changes from clip to clip too: every second clip leads with a two-part title
    out = (combos + fresh) if len(used_keys) % 2 else (fresh + combos)
    out += [h for h in heads if h not in fresh]
    return list(dict.fromkeys(out))[:n]


EMOJI_SETS = {"fail": ["💀😂", "😭💀", "🤡💀", "😵😂"], "funny": ["😂💀", "🤣🔥", "😂😭", "🤡😂"],
              "skill": ["🔥😱", "⚔️🔥", "😎🔥", "💥😱"], "exciting": ["🔥😱", "💥🔥", "⚔️😱", "😱💥"],
              "emotional": ["😤💔", "💔😶", "😤😩"], "rage": ["😤🔥", "🤬😤", "😡💥"],
              "other": ["🔥😱", "👀🔥", "😱👀", "⚡🔥"], "win": ["🏆🔥", "👑🔥", "🏆😎", "💪🏆"]}


def emojis_for(facts: dict, moment: str | None, k: int = 0) -> str:
    """1-2 emojis that fit the moment; k (e.g. how many clips already have titles) picks a different
    pair for the next clip, so the titles of one stream don't all end in the same emojis."""
    keys = event_keys(facts)
    if "lol_victory" in keys:
        sets = EMOJI_SETS["win"]
    elif set(keys) & GOOD_EVENTS:  # a pentakill in a "fail" clip still gets fire, not skulls
        sets = EMOJI_SETS["skill"]
    else:
        sets = EMOJI_SETS.get(moment or "", EMOJI_SETS["other"])
    return sets[k % len(sets)]


# ------------------------------------------------------------------ hashtags

ROLE_TAGS = {"jungle": "#Jungle", "orman": "#Jungle", "support": "#Support", "sup": "#Support", "adc": "#ADC",
             "mid": "#MidLane", "top": "#TopLane"}


def _camel(name: str) -> str:
    parts = re.findall(r"[^\W_]+", name)
    return "".join(p if p.isupper() or any(c.isupper() for c in p[1:]) else p[:1].upper() + p[1:] for p in parts)


def clip_hashtags(*, game_tag: str | None, facts: dict, project_title: str = "", channel_tags=(),
                  lo: int = 3, hi: int = 5) -> list[str]:
    """The hashtags of THIS clip: the creator's channel tag(s) from Settings first (never trimmed,
    YouTube shows the first three), then the game, its champions / agents and its events (pentakill,
    baron steal...), 3-5 in all; the role from the project name or "<Champion>Sekansı" only to reach 3.
    No generic set (#Gameplay #Fail #KomikAnlar)."""
    from .mytemplate import NAME_KINDS

    out: list[str] = []

    def add(t: str | None, generic_ok: bool = False) -> None:
        if not t:
            return
        w = re.sub(r"[^\w]", "", str(t).replace("#", ""), flags=re.UNICODE)
        h = "#" + w
        if (w and len(w) <= 30 and h.casefold() not in {x.casefold() for x in out}
                and (generic_ok or h.casefold() not in GENERIC_TAGS)):
            out.append(h)

    for c in channel_tags or ():
        add(c, generic_ok=True)
    n_chan = len(out)
    room = max(hi, n_chan + lo)
    names = [t["term"] for t in facts.get("terms") or [] if t.get("kind") in NAME_KINDS]
    add(game_tag)
    if names:
        add(_camel(names[0]))
    for e in facts.get("events") or []:
        if len(out) >= room:
            break
        tags = list(e.get("hashtags") or []) or [_camel(str(e.get("label") or ""))]
        add(_camel(tags[0].lstrip("#")) if tags[0].lstrip("#").islower() else tags[0])
    for nm in names[1:2]:
        if len(out) < room:
            add(_camel(nm))
    title = " " + re.sub(r"[^\w]+", " ", (project_title or "").lower()) + " "
    if len(out) - n_chan < lo:
        for w, tag in ROLE_TAGS.items():
            if f" {w} " in title:
                add(tag)
                break
    if len(out) - n_chan < lo and names:
        add(_camel(names[0]) + "Sekansı")
    if len(out) == n_chan:  # an unknown game with nothing detected: one plain tag, never a set
        add("#Gaming", generic_ok=True)
    return out[:room]


# ------------------------------------------------------------------ the editor check (Turkish)

# Measured on 45 broken + 28 good titles (1.2.84): qwen3.5:9b with this prompt caught 22 of the broken ones and
# dropped 1 good one; other prompts / an extra 1-5 score did worse. A help, not a guarantee: the rules above and
# the short-title limit carry most of the load.
JUDGE_SYSTEM = ("You are a strict Turkish editor. For each YouTube Shorts title below decide: would a native Turkish "
                "speaker read it as a correct, natural, meaningful Turkish sentence? Gamer slang (KANKA, LAN, PENTA, "
                "KILL, ULTİ, BARON, SHUTDOWN) and champion names are fine. Mark it bad when any word is a wrong or "
                "made-up form, the suffixes do not fit, the sentence has no clear meaning, or a part does not follow "
                "from the rest. When unsure, mark it bad.\n"
                "Bad examples: \"AĞIR FİYAT ÖDENDİK\" (wrong voice), \"KAPANIŞ İYİ YARDI MI\" (made-up verb), "
                "\"GİZLEDİĞİM AHRI'DEN KULLANMA\" (no meaning).\n"
                "Good examples: \"BARONU ALAMADIK!\", \"KALKAN GELDİ DEDİ AMA ÖLDÜM LAN!\".\n"
                'Answer JSON: {"results": [{"n": <number>, "ok": true|false}]}')
JUDGE_SCHEMA = {"type": "object", "required": ["results"], "properties": {"results": {
    "type": "array", "items": {"type": "object", "required": ["n", "ok"],
                               "properties": {"n": {"type": "integer"}, "ok": {"type": "boolean"}}}}}}
JUDGE_PROBLEM = "a Turkish editor found it unnatural or meaningless: write one simpler, correct sentence"


def judge_core(title: str) -> str:
    from . import style

    return " ".join(style.strip_emojis(re.sub(r"#\w+", " ", title)).split())


def judge(model, titles: list[str], lang: str) -> list[bool]:
    """True = the editor keeps the title. Turkish only (other languages: all True); any error: all True."""
    if lang != "tr" or not titles or model is None:
        return [True] * len(titles)
    try:
        d = model.json(JUDGE_SYSTEM, "\n".join(f"{i}. {judge_core(t)}" for i, t in enumerate(titles, start=1)),
                       JUDGE_SCHEMA, temperature=0.0, retries=1, num_predict=400)
        res = {int(x["n"]): bool(x["ok"]) for x in d.get("results") or []}
    except Exception:  # noqa: BLE001 - the editor is a bonus; the rules already ran
        return [True] * len(titles)
    return [res.get(i, True) for i in range(1, len(titles) + 1)]




# ------------------------------------------------------------------ the scoring editor (Turkish)

# 1.2.84 (second step): the editor gives every candidate a SCORE instead of a yes / no. Three questions (a strict
# editor in English, the same in Turkish, "does it make sense") are asked one by one; each answer's yes-probability
# comes from the answer token's logprob, and the score is the mean of their log-odds, turned back into 0..1. Only
# the best candidate at or above SCORE_MIN is used, otherwise the clip gets a safe title. The threshold leans on
# "reject": a good title thrown away costs nothing, because a correct safe title replaces it.
# Measured (qwen3.5:9b, the default model; 45 broken + 28 good titles of the 1.2.83 / 1.2.84 shadow runs, rules +
# editor): 40/45 broken caught, 5/28 good dropped at 0.54; qwen3:8b was weaker (39/45). The examples in the prompts
# are NOT from that set. The threshold was chosen on that same set: real numbers can be a little lower.
# Details: docs/title-editor.md.
SCORE_PROMPTS = (
    ("You are a very strict Turkish copy editor. You check short YouTube Shorts titles written in CAPITALS by a "
     "small AI that often writes broken Turkish. Gamer slang (KANKA, LAN, PENTA, KILL, ULTİ, BARON, SHUTDOWN) and "
     "champion names are fine. Read the title word by word and ask: is every word a real Turkish word in a correct "
     "form? Do the suffixes, person and voice fit together? Does the whole title say one clear thing a streamer "
     "would really say? If ANY answer is no, or you are not sure, the answer is NO. Most titles you get are broken.\n"
     "NO: \"TAKIMI YENDİRDİK SONRA\", \"OYUNA GİRMEDEN ÖLDÜRÜLDÜM KANKA SAVAŞ\", \"BU ADAMIN HIZI MI LAN?\".\n"
     "YES: \"KULE BENİ VURDU!\", \"ÜÇ KİŞİ ÜSTÜME GELDİ!\", \"BU ADAM ÇOK HIZLI LAN!\".\n"
     "Answer with one word: YES or NO."),
    ("Sen BÜYÜK HARFLE yazılmış YouTube Shorts başlıkları için çok titiz bir Türkçe editörsün. Oyuncu argosu "
     "(KANKA, LAN, PENTA, KILL, ULTİ, BARON, SHUTDOWN) ve şampiyon adları sorun değil. Başlık ancak anadili "
     "Türkçe olan biri tam olarak böyle yazarsa DOĞRU: her kelime gerçek ve doğru çekimli, ekler ve fiil "
     "biçimleri (kişi, çatı, zaman) uyuyor, cümlenin net bir anlamı var ve her parça diğerleriyle bağlantılı. "
     "Uydurma kelime, yanlış ek, anlamsız cümle, anlamsız alıntı ya da birbirine bağlanmayan iki parça varsa YANLIŞ.\n"
     "YANLIŞ: \"TAKIMI YENDİRDİK SONRA\", \"OYUNA GİRMEDEN ÖLDÜRÜLDÜM KANKA SAVAŞ\", \"BU ADAMIN HIZI MI LAN?\".\n"
     "DOĞRU: \"KULE BENİ VURDU!\", \"ÜÇ KİŞİ ÜSTÜME GELDİ!\", \"BU ADAM ÇOK HIZLI LAN!\".\n"
     "Tek kelimeyle cevap ver: DOĞRU ise EVET, YANLIŞ ise HAYIR."),
    ("You check one Turkish YouTube Shorts title written in CAPITALS. Gamer slang and champion names are fine. "
     "Question: does the title say one clear, logical thing that a Turkish streamer would really say about a "
     "moment in a game, and does every part of it follow from the rest? A title whose meaning you have to guess, "
     "a question that makes no sense, or two parts that do not belong together means NO. If unsure: NO.\n"
     "Answer with one word: YES or NO."),
)
SCORE_YES = ("YES", "Y", "EVET", "EV", "E")
SCORE_NO = ("NO", "N", "HAYIR", "HA", "H")
SCORE_MIN = 0.54


def _logit(p: float) -> float:
    import math

    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def score(model, titles: list[str], lang: str) -> list[float]:
    """Editor scores 0..1 (higher = more natural Turkish). Turkish only: other languages, no model or an
    editor error give 1.0 (the rules already ran). An Ollama without logprobs: the yes / no editor
    (1.0 / 0.0)."""
    import math

    if lang != "tr" or not titles or model is None:
        return [1.0] * len(titles)
    fn = getattr(model, "yes_prob", None)
    out: list[float] = []
    for t in titles:
        logits = []
        for system in SCORE_PROMPTS:
            p = None
            if callable(fn):
                try:
                    p = fn(system, judge_core(t), SCORE_YES, SCORE_NO)
                except Exception:  # noqa: BLE001 - the editor is a check on top of the rules
                    p = None
            if p is None:
                return [1.0 if ok else 0.0 for ok in judge(model, titles, lang)]
            logits.append(_logit(float(p)))
        out.append(1 / (1 + math.exp(-sum(logits) / len(logits))))
    return out

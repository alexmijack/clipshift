"""The question at the end of a Short (1.2.109): one short, natural question on screen for the last 2.5 s, so people
have something to answer in the comments. OFF by default: one clip in Edit (clip pref "question"), all new clips in
Settings > Advanced (config "comment_question").

The local AI writes it from what happens in the clip, in the content language, with the same rules as the titles
(titles/natural.py): no "What would you do?" / "Sizce?" template, no clickbait, never an opening a recent question
already had. Nothing good = no question, never a stock phrase. Your own text always wins and needs no AI.
Texts: <project>/questions.json {clip id: {text, lang}}; the openings of the last ones: <settings>/questions.json.
"""

from __future__ import annotations

import json
import re
import threading

from . import config, languages
from .project import Project, read_json, write_json_atomic

FILE = "questions.json"
SHOW_S = 2.5
MIN_S = 1.5  # shorter than this nobody can read it
AFTER_HOOK_S = 0.3
MAX_CHARS = 60
MAX_CJK = 24
REMEMBER = 80
_lock = threading.RLock()

# more stock questions (natural.ASK has the first ones): they fit every clip, so they say nothing about this one
STOCK = {
    "en": [r"\bthoughts\b", r"\brate (this|it)\b", r"\byes or no\b", r"\bagree\b", r"\bright\?$", r"\bwhat about you\b",
           r"\bhas this .*happened to you\b", r"\bcomments?\b", r"\b(was|is) (this|it) (luck|skill)\b", r"\bluck or skill\b"],
    "tr": [r"\bne dersin\b", r"\bne diyorsun", r"\bkat[ıi]l[ıi]yor mu", r"\bka[çc] puan\b", r"\bsence\b", r"\bba[şs][ıi]n[ıi]za geldi mi\b",
           r"\byorum", r"\b[şs]ans m[ıi]\b", r"\byetenek mi\b", r"\bde[ğg]il mi\?$"],
    "es": [r"\bqué piensas\b", r"\bqué opinas\b", r"\bsuerte o\b", r"\bcomentarios?\b", r"\bte ha pasado\b", r"\bestás de acuerdo\b"],
    "pt": [r"\bo que (você )?acha", r"\bsorte ou\b", r"\bcomentários?\b", r"\bjá aconteceu\b", r"\bconcorda"],
    "de": [r"\bwas denkst du\b", r"\bwas denkt ihr\b", r"\bglück oder\b", r"\bkommentare?n?\b", r"\bschon mal passiert\b", r"\bstimmt ihr\b"],
    "fr": [r"\bvous en pensez\b", r"\bt'en penses\b", r"\bchance ou\b", r"\bcommentaires?\b", r"\bdéjà arrivé\b", r"\bd'accord\b"],
    "hu": [r"\bmit gondol", r"\bszerinted\b", r"\bszerencse vagy\b", r"\bkomment", r"\bveled (is )?(megtörtént|előfordult)", r"\begyetért"],
    "ru": [r"что думае", r"как считае", r"удача или", r"комментари", r"случалось", r"соглас"],
    "ar": [r"ما رأيك", r"حظ أم", r"التعليقات", r"هل حدث", r"هل توافق"],
    "zh": [r"怎么看", r"运气还是", r"评论", r"同意吗", r"你觉得"],
    "ja": [r"と思う", r"運か", r"コメント", r"どうですか", r"経験ある"],
    "pl": [r"\bco (o tym )?(myślisz|sądzi)", r"\bszczęście czy\b", r"\bkomentarz", r"\bzdarzyło\b", r"\bzgadzasz\b"],
}


# ===================================================================== when it is on


def default_on() -> bool:
    return config.get("comment_question") is True


def is_on(prefs: dict) -> bool:
    own = prefs.get("question")
    return own if isinstance(own, bool) else default_on()


def saved(project: Project, cid: str) -> dict | None:
    p = project.dir / FILE
    try:
        return (read_json(p) if p.is_file() else {}).get(cid)
    except Exception:  # noqa: BLE001 - a broken file = no questions yet
        return None


def text_for(project: Project, cid: str, prefs: dict) -> str:
    """What goes on the picture ("" = nothing): your text, else the AI's in the language the texts have now."""
    if not is_on(prefs):
        return ""
    if prefs.get("question_text"):
        return str(prefs["question_text"])
    got = saved(project, cid) or {}
    return str(got.get("text") or "") if got.get("lang") == languages.content_language(None, project) else ""


def window(main: float, lead: float = 0.0, intro: float = 0.0, hook: bool = True) -> tuple[float, float] | None:
    """(start, end) on the video's clock: the last 2.5 s of the clip itself, never together with the hook text
    (the same numbers as clips.build_ass draws the hook with). None = the clip is too short for it."""
    end = lead + main
    start = max(lead, end - SHOW_S)
    if hook:
        start = max(start, intro + min(3.2, main) + (lead - intro) * 0.6 + AFTER_HOOK_S)
    return (round(start, 3), round(end, 3)) if end - start >= MIN_S else None


# ===================================================================== a good question


def own(text) -> str:
    """Your own words, as you typed them (one line, at most 80 signs)."""
    return " ".join(str(text or "").split())[:80]


def clean(text: str, lang: str = "en") -> str:
    """One line, one question mark."""
    from .titles import lexicon

    t = " ".join(lexicon.strip_emoji(str(text or "")).split()).strip(" \"'“”„«»")
    t = re.sub(r"[?？؟!]+$", "", t).strip()
    if not t:
        return ""
    mark = "？" if lang in ("zh", "ja") else "؟" if lang == "ar" else " ?" if lang == "fr" else "?"
    return (("¿" + t.lstrip("¿")) if lang == "es" else t) + mark


def opening(text: str) -> str:
    """Its first two words (four signs in Chinese / Japanese): two questions in a row never start alike."""
    t = re.sub(r"[^\w\s']", "", str(text or "").casefold()).strip()
    if re.search(r"[぀-ヿ一-鿿]", t):
        return t[:4]
    return " ".join(t.split()[:2])


GUIDE_OK = {"tr": {r"\bsence\b"}}  # 1.2.123: the creator's guide asks "Sence ...?" about the clip itself


def problem(text: str, lang: str, used: set[str], guided: bool = False) -> str | None:
    """None = fine, else what is wrong with it (for the AI's second try). guided: the creator's own guide is on (its
    "Sence ...?" opening is theirs; the rest must still be about this clip)."""
    from .analyze import _script_ok, has_profanity
    from .titles import locales, natural

    body = re.sub(r"[?？؟¿\s]+", " ", text).strip()
    if len(body) < (4 if lang in ("zh", "ja") else 8):
        return "too short"
    if len(text) > (MAX_CJK if lang in ("zh", "ja") else MAX_CHARS):
        return "too long"
    if re.search(r"[.!?。！？؟].+[?？؟]", text.strip("¿")) or re.search(r"[#@\n|]", text):
        return "one single question, nothing else"
    if has_profanity(text):
        return "no swearing"
    low = natural._norm(text)
    skip = GUIDE_OK.get(lang, set()) if guided else set()
    if natural.asks_viewer(text, lang) or natural.template_sentences(text, lang) or any(
            re.search(p, low) for lg in dict.fromkeys([lang, "en"]) for p in STOCK.get(lg, []) if p not in skip):
        return "a stock question that fits every video: ask about the one thing that happens here"
    if natural.hype(text, lang) or natural.DASH.search(text):
        return "plain words, no clickbait"
    if not _script_ok(lang, [text], 1) or locales.wrong_language(text, lang):
        return "the wrong language"
    if opening(text) in used:
        return "starts like an earlier one"
    return None


def _recent_path():
    return config.config_dir() / FILE


def recent() -> list[str]:
    try:
        return [str(x) for x in json.loads(_recent_path().read_text(encoding="utf-8")).get("openings") or []]
    except (OSError, ValueError, AttributeError):
        return []


def _keep(project: Project, cid: str, text: str, lang: str) -> None:
    with _lock:
        p = project.dir / FILE
        try:
            data = read_json(p) if p.is_file() else {}
        except Exception:  # noqa: BLE001
            data = {}
        data[cid] = {"text": text, "lang": lang}
        write_json_atomic(p, data)
        write_json_atomic(_recent_path(), {"openings": [*recent(), opening(text)][-REMEMBER:]})


N = 5
EXAMPLES = ("Would you have jumped off that roof?", "Whose fault was the lost car?")
SCHEMA = {"type": "object", "properties": {"questions": {"type": "array", "items": {"type": "string"}, "minItems": N,
                                                         "maxItems": N}}, "required": ["questions"]}
# Turkish "mi" follows the last vowel of the word before it ("askerlik mi", never "askerlik mı")
_MI = {"a": "ı", "ı": "ı", "e": "i", "i": "i", "o": "u", "u": "u", "ö": "ü", "ü": "ü"}


def _harmony_ok(text: str) -> bool:
    low = text.replace("I", "ı").replace("İ", "i").lower()
    for word, v in re.findall(r"([^\W\d_]+) m([ıiuü])(?:y[dms]|s[ıiuü]n|\b)", low):
        last = [c for c in word if c in _MI]
        if last and _MI[last[-1]] != v:
            return False
    return True


# the local model's favourite mistakes in Turkish questions: "girerdin mi" for "girer miydin", "dalarsın mı" for "dalar mısın"
_WOULD_TR = re.compile(r"(\w+?)([aeıiouöü])(r|z)([dt][ıiuü]n|s[ıiuü]n) m[ıiuü]\b")
# a question about what the VIEWER did in your game ("flash attın mı?"), "X'in kime / kimin ..." (two owners)
_ODD_TR = re.compile(r"\w[dt][ıiuü]n m[ıiuü]\b|\w+[ıiuü]n (?:kime|kimin) |\bkimin \w+ (?:yaptı|etti)\b|\bya\?$",
                     re.I)
SCORE_MIN = 0.2  # (the editor was tuned on titles: good Turkish questions get 0.2-0.5 from it, broken ones less)


def fix_tr(text: str) -> str:
    def sub(m: re.Match) -> str:
        v = _MI[m.group(2)]
        return f"{m.group(1)}{m.group(2)}{m.group(3)} m{v}{'s' if m.group(4)[0] == 's' else 'yd'}{v}n"

    text = re.sub(r"(m[ae]l)([ıi])yd([ıi])([mnk]?) m[ıi]\b", r"\1\2 m\2yd\3\4", text)  # "yapmalıydık mı" -> "yapmalı mıydık"
    return _WOULD_TR.sub(sub, text)


def _allowed(project: Project, cand: dict, lang: str) -> set[str]:
    from .titles import banks, quality

    game = banks.project_game(project)
    return quality.project_allowed(game["id"], lang, extra=[f"{game['name']} kanka abi"])


def guidewrite_clean(text: str, lang: str) -> str:
    from .titles import guidewrite

    return guidewrite.clean_q(text, lang)


def write(project: Project, cand: dict, model, lang: str | None = None) -> str | None:
    """The AI's question for one clip, kept in the project. None = nothing good came out: no question.

    Two small steps, because the local model asks well in English and badly in smaller languages: five English
    questions about this moment, then the same five as people say them in the content language. Of the right ones
    the editor's favourite wins."""
    from .analyze import lang_name, scrub_profanity
    from .titles import quality

    lang = lang or languages.content_language(None, project)
    pub = cand.get("publish") or {}
    what = scrub_profanity(str((cand.get("llm") or {}).get("what_happens") or ""))
    if not what:
        return None
    before = saved(project, cand["id"]) or {}
    used = set(recent()) | ({opening(before["text"])} if before.get("text") else set())
    system = "You write very short texts for a gamer's clips. Answer only with JSON that matches the schema."
    allowed = _allowed(project, cand, lang)
    good: list[tuple[float, str]] = []
    notes = ""
    from .titles import guide as guide_mod

    g = guide_mod.on(lang)  # 1.2.123: the creator's guide: its end questions show the tone (never copied), facts only
    tone = ""
    src = None
    if g is not None:
        from .analyze import story_of
        from .titles import guidewrite

        qs = list(g.get("ctas") or []) + [e["cta"] for e in g.get("examples") or [] if e.get("cta")]
        if qs:
            tone = ("\nThe creator's own end questions for OTHER clips show the tone (short, direct, can start with "
                    "\"Sence\"); never copy them: " + " | ".join(qs[:4]))
        meta = project.load_meta()
        from .textutil import sentences

        try:  # the clip's own words (never the AI's guess of what happens)
            tr = project.load_transcript() if project.transcript_path.is_file() else {}
            heard = " ".join(x["text"] for x in sentences(tr, cand["start"], cand["end"]))
        except Exception:  # noqa: BLE001
            heard = ""
        facts = {"events": [{"key": "", "label": x, "word": x} for x in (pub.get("facts") or {}).get("events") or []]}
        src = guidewrite.sources(facts=facts, clip_text=heard,
                                 project_title=meta.get("title") or "", story=story_of(meta), people=g.get("people") or [])
        champ = str((pub.get("facts") or {}).get("champion") or (cand.get("llm") or {}).get("champion") or "")
        anc = guidewrite.anchors(facts=facts, names=[x for x in [champ, *((pub.get("facts") or {}).get("terms") or [])] if x],
                                 story="",
                                 what=heard)
    for _attempt in range(2):
        ask = (f"The clip: {what}\nIts title: {(pub.get('titles') or ['-'])[0]}\n\nI am the player. At the end of the clip I "
               f"put one question to the people who just watched it on the screen, so they answer in the comments. Write {N} "
               "different ones in simple English, 3 to 8 words each. A viewer answers with an opinion or a choice of their own "
               "about THIS moment: who was at fault, whether they would have gone in, which one they would pick, what they "
               "would have done with that item. Two examples from OTHER clips, never to be used again: "
               f"\"{EXAMPLES[0]}\", \"{EXAMPLES[1]}\". Only things that are in the note above. Bad: a quiz about what was shown (\"How many flashed?\"), \"What do you think?\", "
               "\"Was it luck?\", names of teammates, emoji, and anything that fits every video." + notes)
        try:
            got = [str(x) for x in model.json(system, ask, SCHEMA, temperature=0.8, num_predict=300).get("questions") or []]
            got = [q for q in got if not any(w in q.lower() for w in ("roof", "lost car"))]  # (copied from the examples)
            if lang != "en" and got:
                say = (f"Say these {len(got)} questions in {lang_name(lang)} the way a young gamer says them to a friend: short, "
                       "correct grammar, everyday words, informal \"you\", same meaning, not word by word. Keep game words "
                       "that players use as they are. The same order." + tone + "\n"
                       + "\n".join(f"{i}. {q}" for i, q in enumerate(got, 1)))
                got = [re.sub(r"^\s*\d+[.)]\s*", "", str(x)) for x in
                       model.json(system, say, {**SCHEMA, "properties": {"questions": {
                           "type": "array", "items": {"type": "string"}, "minItems": len(got), "maxItems": len(got)}}},
                           temperature=0.2, num_predict=300).get("questions") or []]
        except Exception:  # noqa: BLE001 - a question is an extra, never an error
            return None
        why, fine = [], []
        for raw in got[:N]:
            t = guidewrite_clean(raw, lang) if g is not None else clean(raw, lang)
            t = fix_tr(t) if lang == "tr" else t
            bad = problem(t, lang, used, guided=g is not None) if t else "empty"
            if bad is None and src is not None:
                from .titles import guidewrite

                bad = next(iter(guidewrite.unsupported(t, src)), None) or (
                    "copies the creator's example" if guidewrite.copies(t, g, "description", n=4) else None) or (
                    "a word the creator never uses" if guidewrite.banned(t) else None) or (
                    "name the one thing that happens here (the champion, the play, a word that was said)"
                    if guidewrite.hollow(t, anc) else None) or (guidewrite.broken_text(t) or None) or (
                    "wrong grammar" if guidewrite.WRONG_MI_TR.search(t) else None)
            if bad is None and lang == "tr" and (not _harmony_ok(t) or _ODD_TR.search(t)):
                bad = "wrong grammar"
            if bad is None:
                bad = next(iter(quality.problems(t, lang=lang, allowed=allowed, reliable=None)), None)
            if bad is None:
                fine.append(t)
            else:
                why.append(bad)
        if g is not None:  # 1.2.123: the editor dislikes the guide's own "Sence ..." opening: it reads the rest
            from .titles import guidewrite

            scored = quality.score(model, [guidewrite.question_score_text(t) for t in fine], lang)
        else:
            scored = quality.score(model, fine, lang)
        good += [(x, t) for x, t in zip(scored, fine) if x >= SCORE_MIN]
        if good:
            text = max(good, key=lambda g: g[0])[1]
            _keep(project, cand["id"], text, lang)
            return text
        notes = "\nOther ones than last time, simpler."
    gq = str(pub.get("guide_question") or "") if g is not None else ""
    if gq and src is not None:  # 1.2.123: the description's own checked question (same rules, about this clip)
        from .titles import guidewrite

        t = guidewrite.clean_q(gq, lang)
        if problem(t, lang, used, guided=True) is None and not guidewrite.unsupported(t, src) \
                and not guidewrite.hollow(t, anc) and not guidewrite.banned(t) and not guidewrite.broken_text(t) \
                and not guidewrite.WRONG_MI_TR.search(t):
            _keep(project, cand["id"], t, lang)
            return t
    return None


def after_texts(project: Project, cand: dict, model) -> None:
    """The clip's texts were just written: its question too, when the switch for all clips is on."""
    if default_on() and not saved(project, cand["id"]):
        write(project, cand, model)

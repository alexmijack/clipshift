"""Three title options per clip (1.2.89), picked with one tap on the card / in the share preview.

The 1.2.84 title system writes 5 candidates a round and its editor scores them; the best ones that
pass (best score first) are the options. When fewer than 3 pass, the rest are safe titles (events,
moment, champion: always correct, never a quote), each clearly different from the others. Option 1
(the best score) is the clip's title until you tap another one; the tapped one becomes the clip's chosen
title (the Easy card title, web/easy.py) and is what every share uses. A title you type stays yours.

"Write again" asks for 3 new options: titles too close to the old ones go last (avoid=...).
"""

from __future__ import annotations

import re

N_OPTIONS = 3


def _words(text: str) -> set[str]:
    return {w.casefold() for w in re.findall(r"[^\W_]+", text or "") if len(w) > 1}


def _core(text: str) -> str:
    from .quality import _core_key

    return _core_key(text)


def different(a: str, b: str) -> bool:
    """Two options must read differently: not the same words, not mostly the same words."""
    if _core(a) == _core(b):
        return False
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return True
    return len(wa & wb) / len(wa | wb) < 0.75


def keep_words(facts: dict | None, champion: str | None) -> set[str]:
    """Names / game terms that stay as written when a title is tidied (the 1-2 key words in capitals)."""
    from . import natural, quality

    out = set(natural.KEY_TERMS)
    for name in (champion, quality.main_name(facts or {})):
        for w in str(name or "").split():
            out.add(w.lower())
    return out


def build(titles: list[dict], *, facts: dict | None = None, moment: str | None = None, lang: str = "en",
          what: str = "", champion: str | None = None, used=(), avoid=(), extra=(), seen=(),
          strict_off: bool = False, said=()) -> list[dict]:
    """[{text, style, score?}] x 3 (always 3, all different). titles: the title system's list, best
    first (AI titles with the editor's score, then safe ones). avoid: the clip's old options (Write
    again), seen: every option this clip ever showed (1.2.104: never shown again while new ones exist),
    used: the project's other titles (safe titles pick unused heads first). extra: more fallback titles.
    1.2.104: every option is tidied to the style (titles.profiles.rules: the channel first, then the content
    language's profile), clickbait is dropped (titles.natural), and the three get different shapes."""
    from . import modern, natural, profiles, quality

    rules = profiles.rules(lang)
    if strict_off:
        rules = {**rules, "modern": False}
    keep = keep_words(facts, champion)
    avoid = [a for a in avoid or () if a]
    seen = [a for a in seen or () if a]
    out: list[dict] = []

    def fix(text: str) -> str:  # tidied, then its form drawn from the measured spread (#Shorts comes at sharing)
        return natural.vary(natural.tidy(text, lang, rules, keep), lang, rules, keep) if text else text

    strict = bool(rules.get("modern"))
    gate = [True]  # off only for the very last pass: three choices are always shown

    def ok(text: str, fresh: bool, shape: bool, again: bool = False) -> bool:
        if not text or not text.strip() or natural.hype(text, lang) or natural.asks_viewer(text, lang):
            return False
        if strict and gate[0] and modern.problems(text, lang, rules):
            return False  # 1.2.122: 20-40 characters, one word in capitals, one emoji, no "?!" (the modern form)
        if not again and any(not different(text, a) for a in seen):
            return False  # shown on this clip before: never again while anything new is left
        if any(not different(text, o["text"]) for o in out):
            return False
        if shape and natural.structure(text) in {natural.structure(o["text"]) for o in out}:
            return False
        return not (fresh and any(not different(text, a) for a in avoid))

    safe: list[dict] = []
    try:
        k = len(list(used or ()))
        sf = facts or {}
        if rules.get("modern"):  # 1.2.122: "<name> İLE ..." only with the player's own champion, never a name heard
            sf = {**sf, "terms": [t for t in sf.get("terms") or [] if not isinstance(t, dict) or t.get("src") == "game"
                                  or str(t.get("term") or "").casefold() == str(champion or "").casefold()]}
        for core in quality.safe_titles(sf, moment, lang, n=14, what=what, champion=champion,
                                        used=list(used or ()) + avoid + seen):
            emo = quality.emojis_for(facts or {}, moment, k) if rules.get("emoji_share", 0) >= 0.5 else ""
            safe.append({"text": f"{core} {emo}".strip(), "style": "safe"})
    except Exception:  # noqa: BLE001 - safe titles are the fallback; the AI ones still count
        safe = []
    ai = [dict(t, text=fix(t["text"])) for t in titles if t.get("text")]
    # the editor's order, but a title that still reads AI-made goes after the natural ones
    ai = [t for _p, _i, t in sorted((natural.penalty(t["text"], lang, rules) >= 1.5, i, t) for i, t in enumerate(ai))]
    pools = [
        ai,
        [dict(t, text=fix(natural.one_sentence(t["text"]))) for t in safe],
        [{"text": fix(str(x)), "style": "template"} for x in extra or () if x],
    ]
    if strict:  # 1.2.122: three shapes (short / honest curiosity / my own voice), each from the AI first, then safe
        try:
            shaped = modern.safe(facts or {}, moment, lang, champion=champion, what=what,
                                 used=list(used or ()) + avoid + seen)
        except Exception:  # noqa: BLE001 - the older safe titles are still there
            shaped = {}
        mine = [{"text": fix(t), "style": "safe"} for i in range(4) for s_ in modern.SHAPES
                for t in (shaped.get(s_) or [])[i:i + 1]]
        # said: the clip's clearly heard lines (quality.reliable_lines), quoted as they were said
        lines = [str(x).strip().strip('"“”„«» ').rstrip(".…").strip() for x in said or ()]
        lines = sorted((x for x in lines if x), key=lambda x: -_said_rank(x, lang))  # stable: clearest first
        quoted = [{"text": fix(f'"{line}"'), "style": "quote"} for line in lines]
        has_event = bool(quality.event_keys(facts or {}))
        own = quality.own_name(facts or {}) or champion
        # with no event the real words lead only where the built-in lines know little (a laugh, "a moment"):
        # a death or an argument has an honest line of its own (blind test rounds 4-5)
        lead = own if has_event and own else ("quote" if not has_event and modern.weak_moment(moment, what) else None)
        # the older built-in titles keep only their first sentence ("HEAD! TAIL!" reads like a template)
        pools = [ai, mine, quoted, [dict(t, text=fix(natural.one_sentence(t["text"], 1.0))) for t in safe],
                 *pools[2:]]
        picked = _three(pools, lang, ok, lead)
        if len(picked) >= N_OPTIONS:
            return picked
        out.extend(picked)
    for shape in (True, False):  # three different shapes first
        for fresh in (True, False):  # new ideas first; old ones only when nothing else is left
            for pool in pools:
                for t in pool:
                    if len(out) >= N_OPTIONS:
                        return out
                    if ok(t["text"], fresh, shape):
                        item = {"text": t["text"], "style": t.get("style") or "fact"}
                        if t.get("score") is not None:
                            item["score"] = round(float(t["score"]), 3)
                        out.append(item)
            if len(out) >= N_OPTIONS:
                return out
    from . import locales

    # last resort: still three choices, in the clip's language (1.2.99: English only for English clips)
    generic = [fix(g) for g in locales.generic(lang) or locales.generic("en")]
    for strict_pass in ((True, False) if strict else (True,)):
        gate[0] = strict_pass
        for again in (False, True):  # shown titles come back only when nothing else is left at all
            # the clip's own titles before the calm stock lines (zh / ja, a strict pass that found too few)
            for t in [*(x["text"] for pool in pools for x in pool), *generic]:
                if len(out) >= N_OPTIONS:
                    return out
                if ok(t, False, False, again):
                    out.append({"text": t, "style": "safe"})
    return out[:N_OPTIONS]


def _three(pools: list[list[dict]], lang: str, ok, lead: str | None = None) -> list[dict]:
    """1.2.122: one option of each shape (short <= 30, honest curiosity, my own voice), in that order; the AI's
    titles first within a shape (the editor's order), then the safe ones. New ideas first, shown ones never."""
    from . import modern

    cands: list[dict] = []
    for fresh in (True, False):
        for pool in pools:
            for t in pool:
                if t["text"] not in {c["text"] for c in cands} and ok(t["text"], fresh, False):
                    cands.append(t)
    out: list[dict] = []

    def take(t: dict) -> None:
        item = {"text": t["text"], "style": t.get("style") or "fact"}
        if t.get("score") is not None:
            item["score"] = round(float(t["score"]), 3)
        out.append(item)

    for want in modern.SHAPES:
        # my own voice: with no game event, a line I really said in the clip before any written one (with an event,
        # "<champion> ile ... aldım" stays the voice and a quote only fills up)
        if want == "voice" and lead == "quote":
            order = sorted(cands, key=lambda t: t.get("style") != "quote")
        elif lead != "quote":
            order = [t for t in cands if t.get("style") != "quote"] + [t for t in cands if t.get("style") == "quote"]
        else:
            order = cands
        for t in order:
            if t["text"] not in {o["text"] for o in out} and modern.is_shape(t["text"], lang, want) \
                    and all(different(t["text"], o["text"]) for o in out):
                take(t)
                break
    for t in cands:  # a shape nobody wrote: the next best that still reads differently
        if len(out) >= N_OPTIONS:
            break
        if t["text"] not in {o["text"] for o in out} and all(different(t["text"], o["text"]) for o in out):
            take(t)
    if out and lang not in modern.NO_LENGTH and not any(modern.length(o["text"]) <= modern.SHORT_MAX for o in out):
        short = next((t for t in cands if modern.length(t["text"]) <= modern.SHORT_MAX
                      and all(different(t["text"], o["text"]) for o in out[:-1])), None)
        if short:  # at least one option of 30 characters or fewer
            out[-1:] = []
            take(short)
            out.insert(0, out.pop())
    out = out[:N_OPTIONS]
    # option 1 (the one uploaded): the player's own champion with the event first; with no event, the words
    # really said in the clip (blind test round 4: a real quote / "<champion> ile ... aldım" beat the plain lines)
    first = None
    if lead == "quote":
        first = next((o for o in out if o["style"] == "quote"), None)
    elif lead:
        named = [o for o in out if profiles_core(o["text"]).casefold().startswith(lead.casefold())]
        first = next((o for o in named if not modern.curious(o["text"], lang)), named[0] if named else None)
    if first is not None:
        out.remove(first)
        out.insert(0, first)
    return out


def _said_rank(line: str, lang: str) -> float:
    """A spoken line that reads like a reaction: an exclamation, my own voice, 4-8 words; a question to others last."""
    from . import modern

    n = len(line.split())
    return 2.0 * line.endswith(("!", "！")) + 1.0 * modern.voice(line, lang) + 1.0 * (4 <= n <= 8) \
        - 0.5 * line.endswith(("?", "？", "؟"))


def profiles_core(text: str) -> str:
    from . import profiles

    return profiles.core(text)


GENERIC: dict[str, list[str]] = {}  # 1.2.104: the calm last-resort lines live in locales.CALM_OTHER (12 languages)


def with_options(tw: dict, **kw) -> dict:
    """The title system's result with the 3 options first (tw["titles"][0] = option 1 = the one
    uploaded) and tw["options"] = the options with their scores."""
    titles = list(tw.get("titles") or [])
    if (tw.get("checks") or {}).get("style") == "guide":  # 1.2.123: the guide's titles are final (form by code)
        opts = guide_options(titles, avoid=kw.get("avoid") or (), seen=kw.get("seen") or ())
    else:
        opts = build(titles, **kw)
    texts = {key(o["text"]) for o in opts}  # 1.2.104: an option is a re-formed title (caps / emojis drawn): same core
    rest = [t for t in titles if key(t.get("text") or "") not in texts]
    return {**tw, "titles": [{"text": o["text"], "style": o["style"], **({"score": o["score"]} if "score" in o else {})}
                             for o in opts] + rest, "options": opts}


def guide_options(titles: list[dict], avoid=(), seen=()) -> list[dict]:
    """1.2.123: the guide's titles (already in its form and checked), all of them, all different; ones shown on this
    clip before go last (only when nothing new is left)."""
    old = [a for a in list(avoid or ()) + list(seen or ()) if a]
    fresh = [t for t in titles if t.get("text") and all(different(t["text"], a) for a in old)]
    rest = [t for t in titles if t.get("text") and t not in fresh]
    out: list[dict] = []
    for t in fresh + rest:
        if all(different(t["text"], o["text"]) for o in out):
            item = {"text": t["text"], "style": t.get("style") or "story"}
            if t.get("score") is not None:
                item["score"] = round(float(t["score"]), 3)
            out.append(item)
    return out


SEEN_MAX = 60


def seen_of(pub: dict) -> list[str]:
    """Every option this clip has shown (1.2.104 "Change titles": none of them comes back while new ones exist)."""
    return [str(x) for x in pub.get("title_options_seen") or [] if x]


def remember(pub: dict) -> None:
    """Add the clip's current options to its shown list (before new ones replace them)."""
    seen = seen_of(pub) + [str(o.get("text") or "") for o in pub.get("title_options") or [] if o.get("text")]
    pub["title_options_seen"] = list(dict.fromkeys(seen))[-SEEN_MAX:]


def key(text: str) -> str:
    """Letters only, folded, without hashtags / emojis: "BARONU ÇALDIK! 🔥 #Shorts" = "Baronu çaldık"."""
    return _core(re.sub(r"(?<![\w#])#[^\s#]+", " ", text or ""))


def view(pub: dict, current: str | None, norm=lambda x: " ".join(str(x or "").split())) -> dict:
    """{options: [{text, score?, safe}], pick: index of the option that is the clip's title now, or None
    (your own title)}. current: the title the clip will be shared with."""
    opts = [{"text": o["text"], **({"score": o["score"]} if o.get("score") is not None else {}),
             "safe": o.get("style") in ("safe", "template")} for o in pub.get("title_options") or [] if o.get("text")]
    cur = norm(current)
    pick = next((i for i, o in enumerate(opts) if cur and norm(o["text"]) == cur), None)
    return {"options": opts, "pick": pick}

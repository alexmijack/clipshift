"""Long-video metadata in the creator's style (My style, Brand kit): the full stream / match as
a 16:9 YouTube video, or a best-of montage.

From the analyzed clips (what happens, facts, moment type) the local LLM writes 6 titles and
the long description ("... ile karşınızdayım!" opener, one story paragraph, "İyi seyirler!",
like / subscribe / comment CTA), checked against the style rules and written again when they
fail; hashtags and tags follow the creator's long-video pattern. Without a style of their own
(1.2.109) titles/longtext.py writes them: natural, from the certain facts of the match.

Saved in highlights.json -> "long_metadata" (cached per clip list, style and model).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Callable

from . import languages
from .errors import ClipShiftError
from .project import Project, read_json, write_json_atomic
from .textutil import sentences
from .titles import style as style_mod

MAX_ITEMS = 12
VERSION = 2  # 2: 1.2.109 natural texts without a style of your own


def _merge_facts(facts: list[dict]) -> dict:
    events, terms, seen_e, seen_t = [], [], set(), set()
    for f in facts:
        for e in f.get("events") or []:
            if e["key"] not in seen_e:
                seen_e.add(e["key"])
                events.append(e)
        for t in f.get("terms") or []:
            if t["term"].casefold() not in seen_t:
                seen_t.add(t["term"].casefold())
                terms.append(t)
    return {"events": events, "terms": terms}


def _moment(items: list[dict]) -> str:
    counts: dict[str, int] = {}
    for c in items:
        m = (c.get("llm") or {}).get("moment_type") or "other"
        counts[m] = counts.get(m, 0) + 1
    return max(counts, key=counts.get) if counts else "other"


def context(meta: dict, game: dict, items: list[dict], facts: dict, kind: str) -> str:
    from .titles import banks

    lines = []
    for i, c in enumerate(items, start=1):
        llm = c.get("llm") or {}
        lines.append(f"{i}. ({llm.get('moment_type') or 'moment'}) {llm.get('what_happens') or (c.get('text') or '')[:200]}")
    what = "the whole match / stream as one long video" if kind == "full" else "a best-of compilation of these moments"
    return f"""Video: {what}
Stream / video title: {meta.get('title', '')}
Game: {game['name'] if game.get('known') else 'unknown (never name or guess a game)'}
Match facts (from the game screen and the words, reliable): {banks.facts_text(facts) or 'none'}

The best moments, in order:
{chr(10).join(lines)}"""


def write(project: Project, items: list[dict] | None = None, *, kind: str = "full", lang: str | None = None,
          force: bool = False, on_stage: Callable[[str], None] | None = None, model_name: str | None = None) -> dict:
    """{titles, description, hashtags, tags, checks}; items: candidates (default: the top analyzed clips)."""
    from . import llm
    from .analyze import SYSTEM, _forbidden, game_names, lang_name, too_similar
    from .titles import banks, feedback, glossary as glossary_mod

    hl_path = project.dir / "highlights.json"
    if not hl_path.is_file():
        raise ClipShiftError("No highlights yet for this project.")
    hl = read_json(hl_path)
    meta = project.load_meta()
    lang = languages.content_language(lang, project)
    if items is None:
        items = sorted([c for c in hl["candidates"] if (c.get("publish") or {}).get("available")],
                       key=lambda c: c["rank"])[:MAX_ITEMS]
        items = sorted(items, key=lambda c: c["start"])
    if not items:
        raise ClipShiftError("Analyze the clips with the AI first.")
    game = banks.project_game(project)
    from .titles import mytemplate

    mine = mytemplate.for_project(style_mod.active(lang), project, game, lang) or style_mod.sample()
    gid = game["id"]
    bank = banks.get(gid)
    transcript = project.load_transcript() if project.transcript_path.is_file() else {}
    facts = _merge_facts([banks.clip_facts(bank, c, transcript) for c in items])
    clip_text = "\n".join(x["text"] for c in items for x in sentences(transcript, c["start"], c["end"]))[:4000]
    strong = llm.metadata_boost()
    name = model_name or (llm.choose_model(ignore_fast=True) if strong else llm.choose_model())
    payload = [VERSION, kind, name, lang, gid, style_mod.digest(lang, gid, "long") if style_mod.active(lang) else "sample",
               [[c["id"], c["start"], c["end"], (c.get("llm") or {}).get("what_happens")] for c in items]]
    from .analyze import story_of

    if story_of(meta):  # 1.2.123: the creator's note (only when there is one: other keys stay the same)
        payload.append(story_of(meta))
    key = hashlib.sha1(json.dumps(payload, ensure_ascii=False).encode()).hexdigest()[:20]
    cache = project.cache_dir / "llm" / f"long_{key}.json"
    if cache.is_file() and not force:
        return read_json(cache)
    if on_stage:
        on_stage("long_writing")
    gl = glossary_mod.build(transcript, lang, meta.get("title", ""), game["name"], game=game["name"] or None,
                            game_terms=banks.glossary_terms(bank), extra_allowed=banks.caps_words(bank))
    facts, b = _basis(project, meta, game, facts, kind, lang)
    used: list[str] = []  # a full-match title names the same champions as its clips: that's fine
    ctx = context(meta, game, items, facts, kind)
    moment = _moment(items)
    what = "; ".join(((c.get("llm") or {}).get("what_happens") or "")[:160] for c in items[:6])
    known = bool(game.get("known"))
    if not style_mod.active(lang):
        out = _natural(project, hl, items, name=name, lang=lang, game=game, bank=bank, gl=gl, facts=facts, moment=moment, kind=kind, b=b)
        write_json_atomic(cache, out)
        if kind == "full":
            _keep(hl_path, out)
        return out
    if kind == "full":  # 1.2.109: what is certain about the match, and its names count as known words
        from .titles import longtext

        ctx += "\n\nCertain facts of this match:\n" + longtext.facts_lines(b["m"], b["minutes"])
        gl.allowed.update(w.casefold() for n in b["names"] for w in n.split())
    if mine.get("guide"):  # 1.2.123: the creator's own guide (form by code, words by the AI, facts only)
        out = _guided(project, mine["guide"], meta=meta, name=name, lang=lang, game=game, bank=bank, gl=gl, facts=facts,
                      b=b, ctx=ctx, what=what, clip_text=clip_text, moment=moment, kind=kind, items=items, strong=strong)
        write_json_atomic(cache, out)
        if kind == "full":
            _keep(hl_path, out)
        return out
    with llm.session(name) as model:
        tw = style_mod.write_titles(
            model, mine, system=SYSTEM, context=ctx, lang=lang, lang_label=lang_name(lang), fmt="long",
            gid=gid if known else None, game_name=game["name"] if known else "", what_happens=what,
            facts=banks.facts_text(facts), clip_text=clip_text, glossary=gl, used_titles=used,
            too_similar=too_similar, forbidden=_forbidden(gid), moment=moment,
            liked=feedback.examples(lang, "gaming")[0], strong=strong, game_names=game_names())
        if kind == "full":
            tw["titles"] = _with_plain(model, tw["titles"], b["plain"], mine, lang, moment, set(b["names"]))
        title = (tw["titles"] or [{"text": meta.get("title") or ""}])[0]["text"]
        d = style_mod.write_description(
            model, mine, system=SYSTEM, context=ctx, lang=lang, lang_label=lang_name(lang), fmt="long",
            gid=gid if known else None, game_name=game["name"] if known else "", what_happens=what,
            facts=banks.facts_text(facts), clip_text=clip_text, title=title, glossary=gl, forbidden=_forbidden(gid),
            strong=strong)
        if mine.get("template") and d["text"] and style_mod.person_problem(d["text"].split("\n\n")[0], lang):
            # "the player on Kayle reacts ...": your own video is never told about you; the template's plain text instead
            d["text"] = mytemplate.fallback_description(mine, "long", lang, game["name"] if known else "", facts)
    j = {"moment_type": moment}
    hashtags = style_mod.build_hashtags(mine, fmt="long", gid=gid if known else None,
                                        game_name=game["name"] if known else "", facts=facts, moment=moment,
                                        clip_text=clip_text, llm=d["mood_hashtags"], lang=lang,
                                        forbidden=_forbidden(gid))
    tags = style_mod.build_tags(mine, fmt="long", gid=gid if known else None, game_name=game["name"] if known else "",
                                facts=facts, moment=j["moment_type"], llm=d["search_tags"],
                                bank_tags=banks.build_tags(bank, facts, moment, lang), forbidden=_forbidden(gid),
                                lang=lang)
    out = {"kind": kind, "titles": [t["text"] for t in tw["titles"]], "title_styles": [t["style"] for t in tw["titles"]],
           "description": style_mod.compose(d["text"], hashtags) if d["text"] else "", "body": d["text"],
           "hashtags": hashtags, "tags": tags, "language": lang, "model": name, "strong": strong,
           "game": {"id": gid, "name": game["name"]}, "clips": [c["id"] for c in items],
           "checks": {**tw["checks"], "description": d["problems"]},
           "profile": "my_style" if style_mod.active(lang) else "sample",
           "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    write_json_atomic(cache, out)
    if kind == "full":
        _keep(hl_path, out)
    return out


MATCH_EVENT = {"penta": "lol_pentakill", "quadra": "lol_quadrakill", "triple": "lol_triplekill", "double": "lol_doublekill"}


def guide_facts(facts: dict, m: dict | None) -> dict:
    """The clips' facts + what the match data says for sure (result, best multikill) as events."""
    events = list(facts.get("events") or [])
    keys = {e.get("key") for e in events}
    extra = []
    if m:
        res = {"win": "lol_victory", "lose": "lol_defeat"}.get(str(m.get("result") or ""))
        if res and res not in keys:
            extra.append({"key": res, "word": "", "label": "Victory" if res == "lol_victory" else "Defeat", "hashtags": [],
                          "tags": []})
        multi = str(m.get("multi") or "").lower()
        key = next((v for k, v in MATCH_EVENT.items() if k in multi), None)
        if key and key not in keys:
            extra.append({"key": key, "word": multi, "label": m.get("multi"), "hashtags": [], "tags": []})
    return {**facts, "events": extra + events}


def _guided(project: Project, g: dict, *, meta: dict, name: str, lang: str, game: dict, bank: dict, gl, facts: dict,
            b: dict, ctx: str, what: str, clip_text: str, moment: str, kind: str, items: list[dict], strong: bool) -> dict:
    from . import llm
    from .analyze import SYSTEM, _forbidden, story_of
    from .titles import banks, guidewrite

    known = bool(game.get("known"))
    gid = game["id"] if known else None
    gf = guide_facts(facts, b.get("m"))
    champion = b.get("mine") or None
    certain = bool((b.get("m") or {}).get("champion"))
    ev = None if certain else _events_champion(project)
    if ev:  # the match data's champion, not the name's guess (the guess leaves the facts too)
        from .titles import mytemplate

        champion, certain = ev, True
        gf = {**gf, "terms": [{"term": ev, "kind": mytemplate.NAME_KINDS[0], "src": "game"}]
              + [t for t in gf.get("terms") or [] if isinstance(t, dict) and t.get("kind") not in mytemplate.NAME_KINDS]}
    with llm.session(name) as model:
        tw = guidewrite.write_titles(
            model, g, system=SYSTEM, context=ctx, lang=lang, fmt="long", gid=gid, game_name=game["name"] if known else "",
            what_happens=what, facts_text=banks.facts_text(gf), facts=gf, clip_text=clip_text, glossary=gl,
            used_titles=[], forbidden=_forbidden(game["id"]), moment=moment, champion=champion, story=story_of(meta),
            project_title=meta.get("title") or "")
        title = (tw["titles"] or [{"text": meta.get("title") or ""}])[0]["text"]
        d = guidewrite.write_description(
            model, g, system=SYSTEM, context=ctx, lang=lang, fmt="long", gid=gid, game_name=game["name"] if known else "",
            what_happens=what, facts_text=banks.facts_text(gf), facts=gf, clip_text=clip_text, title=title, glossary=gl,
            forbidden=_forbidden(game["id"]), story=story_of(meta), project_title=meta.get("title") or "",
            champion=champion, moment=moment, champion_certain=certain)
    hashtags = guidewrite.hashtags(g, fmt="long", gid=gid, game_name=game["name"] if known else "", facts=gf,
                                   champion=champion, moment=moment, forbidden=_forbidden(game["id"]))
    tags = guidewrite.tags(g, gid=gid, game_name=game["name"] if known else "", facts=gf, champion=champion,
                           bank_tags=banks.build_tags(bank, gf, moment, lang), fmt="long")
    return {"kind": kind, "titles": [t["text"] for t in tw["titles"]], "title_styles": [t["style"] for t in tw["titles"]],
            "description": style_mod.compose(d["text"], hashtags) if d["text"] else "", "body": d["text"],
            "hashtags": hashtags, "tags": tags, "language": lang, "model": name, "strong": strong,
            "game": {"id": game["id"], "name": game["name"]}, "clips": [c["id"] for c in items],
            "checks": {**tw["checks"], "description": d["problems"]}, "hook": tw.get("hook") or "",
            "profile": "guide", "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def _keep(hl_path, out: dict) -> None:
    hl = read_json(hl_path)  # re-read: other jobs may have saved meanwhile
    hl["long_metadata"] = out
    write_json_atomic(hl_path, hl)


def _events_champion(project: Project) -> str | None:
    """1.2.123 (guide mode only): the player's champion from the project's own match data when the recording holds
    exactly ONE match (also one that started before the recording, which match_facts leaves out): better than a guess
    from the project name ("liss panth kha" reads as Pantheon)."""
    try:
        ge = read_json(project.dir / "game_events.json")
    except Exception:  # noqa: BLE001 - no match data
        return None
    if not isinstance(ge, dict) or not ge.get("used") or str(ge.get("confidence") or "") not in ("high", "medium"):
        return None
    matches = [x for x in ge.get("matches") or [] if isinstance(x, dict)]
    return str(matches[0].get("champion") or "") or None if len(matches) == 1 else None


def _basis(project: Project, meta: dict, game: dict, facts: dict, kind: str, lang: str) -> tuple[dict, dict]:
    """What is certain: (facts with the biggest event first and YOUR champion only, {m, names, mine, event, plain, minutes})."""
    from .titles import longtext, mytemplate, quality

    title = str(meta.get("title") or "")
    m = longtext.match_facts(project) if kind == "full" else None
    names = [t["term"] for t in facts.get("terms") or [] if t.get("kind") in mytemplate.NAME_KINDS]
    facts = {**facts, "events": longtext.ranked(facts.get("events") or [])}
    event = next((str(e.get("label") or "") for e in facts["events"]), "")
    mine = (m or {}).get("champion") or quality.champion_in(title, game["id"])
    if mine:  # (yours, not one of the other nine)
        names = [mine, *[n for n in names if n != mine]]
        facts["terms"] = [{"term": mine, "kind": mytemplate.NAME_KINDS[0]}]
    gname = game["name"] if game.get("known") else ""
    return facts, {"m": m, "names": names, "mine": mine or "", "event": event,
                   "minutes": float(meta.get("duration") or 0) / 60,
                   "plain": longtext.plain_titles(m, gname, names[:1] if mine else [], event, title, lang)}


def _with_plain(model, titles: list[dict], plain: list[str], mine: dict, lang: str, moment: str, names: set[str]) -> list[dict]:
    """Your style: only titles the editor understands, then the plain ones in the same look. Never none."""
    from .titles import mytemplate, quality

    ok = [t for t, x in zip(titles, quality.score(model, [t["text"] for t in titles], lang)) if x >= quality.SCORE_MIN]
    for core in plain:
        core = core.split(" | ")[0]
        text = (mytemplate.finish_title(core, "long", mine, lang, moment, names=names) if mine.get("template")
                else style_mod.fix_title(core, lang, moment, names=names))
        if text not in {t["text"] for t in ok}:
            ok.append({"style": "plain", "text": text})
    return ok[:6]


def _natural(project: Project, hl: dict, items: list[dict], *, name: str, lang: str, game: dict, bank: dict, gl,
             facts: dict, moment: str, kind: str, b: dict) -> dict:
    """No style of the creator's own: plain, natural texts from what is certain (titles/longtext.py)."""
    from . import llm
    from .analyze import SYSTEM, _forbidden, has_profanity, lang_name, scrub_profanity, too_similar
    from .titles import banks, is_rude, longtext, quality

    gid = game["id"]
    moments = [scrub_profanity(str((c.get("llm") or {}).get("what_happens") or ""))[:170] for c in items]
    gname = game["name"] if game.get("known") else ""
    allowed = quality.project_allowed(gid, lang, extra=[*gl.terms, *b["names"]])
    with llm.session(name) as model:
        got = longtext.write(model, system=SYSTEM, lang=lang, lang_label=lang_name(lang), game_name=gname, m=b["m"],
                             minutes=b["minutes"], moments=[x for x in moments if x][:6],
                             allowed=allowed, forbidden=_forbidden(gid),
                             rude=lambda t: has_profanity(t) or is_rude(t, lang), too_similar=too_similar, plain=b["plain"],
                             name=b["mine"], event=b["event"])
    tag = "".join(w[:1].upper() + w[1:] for w in re.findall(r"\w+", gname)) or None
    hashtags = quality.clip_hashtags(game_tag=tag, facts=facts, lo=1)
    return {"kind": kind, "titles": got["titles"], "title_styles": ["natural"] * len(got["titles"]),
            "description": style_mod.compose(got["body"], hashtags) if got["body"] else "", "body": got["body"],
            "hashtags": hashtags, "tags": banks.build_tags(bank, facts, moment, lang), "language": lang, "model": name,
            "strong": False, "game": {"id": gid, "name": game["name"]}, "clips": [c["id"] for c in items],
            "checks": got["checks"], "profile": "natural",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def saved(project: Project) -> dict | None:
    p = project.dir / "highlights.json"
    return (read_json(p).get("long_metadata") if p.is_file() else None) or None

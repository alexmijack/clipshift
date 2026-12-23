"""1.2.89: three title options per clip, picked with one tap.

Always 3 different options (the best-scored AI titles first, safe titles fill up), the analysis keeps them
(new clips, Write again, title regeneration), one tap makes an option the clip's title and that title is
what (fake) YouTube gets; without a tap option 1 is shared; a typed title is never replaced by anything
automatic; Write again brings 3 new ones; manual clips get the same options.
"""

from __future__ import annotations

import contextlib
import json

import pytest

from sharkyclips import analyze, config
from sharkyclips.project import read_json, write_json_atomic
from sharkyclips.titles import options, shortform
from test_game_metadata import LOL_TALK, FakeLLM, _project as _meta_project
from test_publishing import _client, _drive, _idle, _project, _wait, cfg, yt  # noqa: F401 - fixtures

OPTS = [{"text": "VIKTOR İLE PENTAKILL ATTIM! 🔥😱", "style": "punchy", "score": 0.81},
        {"text": "BEŞİNİ DE TEK BAŞIMA İNDİRDİM! ⚔️🔥", "style": "safe"},
        {"text": "RAKİP TAKIMI SİLDİM, EKİP ŞOKTA! 😎🔥", "style": "story", "score": 0.66}]


# ===================================================================== the options themselves


@pytest.mark.parametrize("lang", ["tr", "en", "de", "ja"])
def test_always_three_different_options(lang):
    facts = {"events": [{"key": "lol_pentakill"}], "terms": [{"term": "Viktor", "kind": "champions"}]}
    for titles in ([], [{"text": "Only one AI title", "score": 0.7}],
                   [{"text": "SAME TITLE", "score": 0.9}, {"text": "same title!", "score": 0.8},
                    {"text": "Same   Title 🔥", "score": 0.7}]):
        for f in (facts, {}):
            opts = options.build(titles, facts=f, moment="skill", lang=lang)
            assert len(opts) == 3, (lang, titles, f)
            texts = [o["text"] for o in opts]
            assert all(options.different(a, b) for i, a in enumerate(texts) for b in texts[i + 1:]), texts


def test_best_scored_first_then_safe_titles():
    titles = [{"text": "KULE ALTINDA 1V4 CLUTCH! 😱", "style": "shock", "score": 0.9},
              {"text": "BU PENTAKILL NASIL GELDİ? 👀", "style": "question", "score": 0.7}]
    facts = {"events": [{"key": "lol_pentakill"}], "terms": []}
    opts = options.build(titles, facts=facts, moment="skill", lang="tr")
    # 1.2.104: tidied to the language's measured style (no whole-caps title), same order and words
    assert [options.key(o["text"]).casefold() for o in opts[:2]] == [options.key(t["text"]).casefold() for t in titles]
    from sharkyclips.titles.quality import EVENT_TITLES_TR

    assert opts[0]["score"] == 0.9 and opts[2]["style"] == "safe"
    assert any(options.key(opts[2]["text"]).casefold() == options.key(h).casefold()
               for h in EVENT_TITLES_TR["lol_pentakill"] if "{c}" not in h)


def test_write_again_prefers_new_titles():
    facts = {"events": [{"key": "lol_baron_steal"}], "terms": []}
    first = options.build([], facts=facts, moment="exciting", lang="tr")
    again = options.build([], facts=facts, moment="exciting", lang="tr", avoid=[o["text"] for o in first])
    assert len(again) == 3 and not set(o["text"] for o in again) & set(o["text"] for o in first)


def test_with_options_puts_the_options_first():
    tw = {"titles": [{"text": "A great play in the river", "style": "fact", "score": 0.8},
                     {"text": "A great play in the river!", "style": "x"},
                     {"text": "We fought for the whole lane", "style": "shock", "score": 0.6}], "checks": {}}
    out = options.with_options(tw, facts={}, moment="other", lang="en")
    assert [t["text"] for t in out["titles"][:3]] == [o["text"] for o in out["options"]]
    assert out["titles"][0]["text"] == "A great play in the river" and len(out["options"]) == 3


def test_view_knows_the_picked_option_also_as_preview_text():
    pub = {"title_options": OPTS}
    assert options.view(pub, OPTS[1]["text"], norm=options.key)["pick"] == 1
    shown = shortform.views_title(OPTS[2]["text"], "tr")  # what the preview saves when you edit nearby
    assert options.view(pub, shown + " #Shorts", norm=options.key)["pick"] == 2
    assert options.view(pub, "Kendi başlığım", norm=options.key)["pick"] is None


# ===================================================================== the analysis keeps them


def test_analysis_writes_three_options_and_write_again_brings_new_ones(monkeypatch):
    from sharkyclips import llm

    p = _meta_project("to-lol", "viktor ranked", LOL_TALK)
    cand = {"id": "c01", "rank": 1, "start": 10.0, "end": 30.0, "duration": 20.0, "hype_score": 80, "hype_raw": 0.4,
            "signal_scores": {}, "text": LOL_TALK, "reasons": [{"t": 15, "code": "lol_pentakill", "value": "Viktor"}]}
    write_json_atomic(p.dir / "highlights.json", {"mode": "gaming", "duration": 120, "candidates": [cand]})
    fake = FakeLLM()

    @contextlib.contextmanager
    def lazy(model=None):
        yield fake

    monkeypatch.setattr(llm, "lazy_session", lazy)
    monkeypatch.setattr(llm, "session", lazy)
    analyze.analyze_project(p, out_lang="tr", translate=False)
    pub = read_json(p.dir / "highlights.json")["candidates"][0]["publish"]
    opts = pub["title_options"]
    assert len(opts) == 3 and len({o["text"] for o in opts}) == 3
    assert pub["titles"][:3] == [o["text"] for o in opts]  # option 1 is the first title (the one shared)
    scored = [o["score"] for o in opts if "score" in o]
    assert scored == sorted(scored, reverse=True)
    # the title regeneration ("Write again" on the card): 3 options again, new ones first
    new = analyze.regenerate_titles(p, "c01")
    assert len(new["title_options"]) == 3
    assert new["titles"][:3] == [o["text"] for o in new["title_options"]]


# ===================================================================== one tap, share


def _with_options(project, cid="c01", opts=OPTS):
    hl = read_json(project.dir / "highlights.json")
    for c in hl["candidates"]:
        if c["id"] == cid:
            c["publish"].update({"titles": [o["text"] for o in opts] + ["Older idea"], "title_options": opts,
                                 "language": "tr"})
    write_json_atomic(project.dir / "highlights.json", hl)


def _card(c, project, cid):
    return next(x for x in c.get(f"/api/share/{project.id}").json()["clips"] if x["id"] == cid)


def test_one_tap_picks_the_title_everywhere():
    project = _project("pub-topt-pick", 2)
    _with_options(project)
    with _client() as c:
        card = _card(c, project, "c01")
        assert [o["text"] for o in card["title_choice"]["options"]] == [o["text"] for o in OPTS]
        assert card["title_choice"]["pick"] == 0 and card["title"] == OPTS[0]["text"]  # default: the best one
        assert card["title_choice"]["options"][1]["safe"] is True
        r = c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 2})
        assert r.status_code == 200 and r.json()["title_choice"]["pick"] == 2
        card = _card(c, project, "c01")
        assert card["title"] == OPTS[2]["text"] and card["title_choice"]["pick"] == 2
        v = c.get(f"/api/publish/{project.id}/c01").json()
        assert v["drafts"]["youtube"]["title"] == shortform.views_title(OPTS[2]["text"], "tr")
        assert v["title_choice"]["pick"] == 2
        from sharkyclips.titles.natural import _norm

        assert _norm(OPTS[2]["text"].split("!")[0].split(",")[0]) in _norm(v["drafts"]["tiktok"]["caption"])
        # a clip without options shows none (nothing breaks)
        assert _card(c, project, "c02")["title_choice"] == {"options": [], "pick": None}
        for bad in ({"pick": 3}, {"pick": -1}, {"pick": "x"}, {}):
            assert c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json=bad).status_code == 400


def test_typed_title_stays_until_you_tap_an_option(monkeypatch):
    from sharkyclips.web import app as A

    project = _project("pub-topt-typed", 1)
    _with_options(project)
    with _client() as c:
        c.put(f"/api/publish/{project.id}/c01", json={"drafts": {"youtube": {"title": "Benim başlığım"}}})
        card = _card(c, project, "c01")
        assert card["title"] == "Benim başlığım" and card["title_choice"]["pick"] is None
        # Write again with the AI off: nothing changes, the typed title stays
        monkeypatch.setattr(A, "llm_available", lambda: False)
        r = c.post(f"/api/easy/clips/{project.id}/c01/titles-again").json()
        assert r["job"] is None and r["ai"]["state"] == "unavailable"
        assert _card(c, project, "c01")["title"] == "Benim başlığım"
        # an automatic title rewrite (new options) never replaces the typed title
        monkeypatch.setattr(A, "llm_available", lambda: True)

        def fake_regen(project_, cid, **_kw):
            hl = read_json(project_.dir / "highlights.json")
            pub = hl["candidates"][0]["publish"]
            new = [{"text": "YENİ BAŞLIK BİR! 🔥", "style": "fact", "score": 0.9},
                   {"text": "BAMBAŞKA İKİNCİ FİKİR! 😱", "style": "safe"}, {"text": "ÜÇÜNCÜ YEPYENİ BAŞLIK! 👀", "style": "safe"}]
            pub["titles"], pub["title_options"] = [o["text"] for o in new], new
            write_json_atomic(project_.dir / "highlights.json", hl)
            return pub

        monkeypatch.setattr(analyze, "regenerate_titles", fake_regen)
        r = c.post(f"/api/easy/clips/{project.id}/c01/titles-again").json()
        assert r["job"] and r["ai"]["state"] == "writing"
        _wait(_idle, 60)
        card = _card(c, project, "c01")
        assert card["title"] == "Benim başlığım" and card["title_choice"]["pick"] is None
        assert card["title_choice"]["options"][0]["text"] == "YENİ BAŞLIK BİR! 🔥"
        # one tap: the option replaces the typed title (your choice); typing again is still possible
        c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 1})
        assert _card(c, project, "c01")["title"] == "BAMBAŞKA İKİNCİ FİKİR! 😱"
        c.put(f"/api/publish/{project.id}/c01", json={"drafts": {"youtube": {"title": "Yine benim"}}})
        assert _card(c, project, "c01")["title"] == "Yine benim"


def test_write_again_lets_go_of_a_tapped_option(monkeypatch):
    from sharkyclips.web import app as A

    project = _project("pub-topt-again", 1)
    _with_options(project)
    monkeypatch.setattr(A, "llm_available", lambda: True)

    def fake_regen(project_, cid, **_kw):
        hl = read_json(project_.dir / "highlights.json")
        pub = hl["candidates"][0]["publish"]
        new = [{"text": f"TAZE FİKİR {i}! 🔥", "style": "safe"} for i in ("BİR", "İKİ", "ÜÇ")]
        pub["titles"], pub["title_options"] = [o["text"] for o in new], new
        write_json_atomic(project_.dir / "highlights.json", hl)
        return pub

    monkeypatch.setattr(analyze, "regenerate_titles", fake_regen)
    with _client() as c:
        c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 2})
        c.post(f"/api/easy/clips/{project.id}/c01/titles-again")
        _wait(_idle, 60)
        card = _card(c, project, "c01")
        assert card["title"] == "TAZE FİKİR BİR! 🔥" and card["title_choice"]["pick"] == 0


def _share_and_wait(c, project, cid):
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": [cid], "platforms": ["youtube"], "undo_s": 0})
    assert r.status_code == 200, r.text

    def out():
        _drive(5)
        card = _card(c, project, cid)
        if card["status"]["kind"] == "failed":
            raise AssertionError(card["status"])
        return card["status"]["kind"] == "shared" and _idle()

    _wait(out, 300)


def test_tapped_option_and_untouched_option_reach_fake_youtube(yt):  # noqa: F811
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    project = _project("pub-topt-share", 2)
    _with_options(project, "c01")
    _with_options(project, "c02", [{**o, "text": o["text"].replace("VIKTOR", "AHRI").replace("BEŞİNİ", "DÖRDÜNÜ")
                                    .replace("RAKİP", "KARŞI")} for o in OPTS])
    with _client() as c:
        c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 1})
        _share_and_wait(c, project, "c01")
        _share_and_wait(c, project, "c02")  # never touched: option 1
    titles = sorted(v["snippet"]["title"] for v in yt.videos.values())
    want = sorted([shortform.views_title(OPTS[1]["text"], "tr"),
                   shortform.views_title(OPTS[0]["text"].replace("VIKTOR", "AHRI"), "tr")])
    assert titles == want, titles


# ===================================================================== manual clips


def test_manual_clip_gets_the_same_three_options(monkeypatch):
    """A clip made by hand: the AI's titles come with the same 3 options and the same one tap."""
    from sharkyclips.web import app as A

    monkeypatch.setattr(A, "llm_available", lambda: False)
    config.update(auto_analyze=False, easy_swear_strict=False)  # no AI, no Whisper swear check
    try:
        project = _project("pub-topt-manual", 1)
        meta = json.loads((project.dir / "meta.json").read_text())
        write_json_atomic(project.dir / "meta.json", {**meta, "duration": 30.0})
        with _client() as c:
            r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 6.0, "end": 13.0})
            cid = r.json()["clip_id"]
            _wait(_idle, 120)
            # the AI's texts for it (the title system's result, as the analysis stores it)
            hl = read_json(project.dir / "highlights.json")
            m = next(x for x in hl["candidates"] if x["id"] == cid)
            m["publish"] = {**(m.get("publish") or {}), "available": True, "language": "tr",
                            "titles": [o["text"] for o in OPTS], "title_options": OPTS}
            write_json_atomic(project.dir / "highlights.json", hl)
            card = _card(c, project, cid)
            assert card["manual"] and len(card["title_choice"]["options"]) == 3
            c.post(f"/api/easy/clips/{project.id}/{cid}/title-pick", json={"pick": 2})
            v = c.get(f"/api/publish/{project.id}/{cid}").json()
            assert v["title_choice"]["pick"] == 2
            assert v["drafts"]["youtube"]["title"] == shortform.views_title(OPTS[2]["text"], "tr")
    finally:
        _wait(_idle, 120)
        config.update(auto_analyze=None, easy_swear_strict=None)

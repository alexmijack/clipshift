"""1.2.122 (phase 13): modern titles.

The app measured its own uploads as the creator's style and copied its old titles (ALL CAPS, 2 emojis, "?!"): those
uploads are now left out. Every option: 20-40 characters, at least one of 30 or fewer, at most one word in capitals,
at most one emoji, no "?!" / "!!", no cliché, three different shapes (short / honest curiosity / my own voice), the
champion or the event first, nothing the clip does not show. 2-3 hashtags in the description plus the channel tag.
A shared clip keeps the title it went out with when its titles are written again.
"""

from __future__ import annotations

import pytest

from sharkyclips import channelstyle, history
from sharkyclips.project import read_json, write_json_atomic
from sharkyclips.titles import modern, natural, options, platformtext, profiles, style

EVENTS = [[], ["lol_pentakill"], ["lol_quadrakill"], ["lol_triplekill"], ["lol_doublekill"], ["lol_ace"],
          ["lol_shutdown"], ["lol_first_blood"], ["lol_baron_steal"], ["lol_dragon_steal"], ["lol_baron"],
          ["lol_victory"], ["lol_defeat"], ["outplay"], ["solo_kill"], ["tower_dive"], ["lol_baron_steal", "lol_ace"]]
MOMENTS = ["skill", "fail", "funny", "exciting", "emotional", "rage", "other"]


def _app_posts(ids):
    data = history.load()
    data["posts"] = [{"key": f"k{i}", "platform": "youtube", "video_id": v, "title": "X"} for i, v in enumerate(ids)]
    write_json_atomic(history.path(), data)


@pytest.fixture
def no_channel(monkeypatch):
    monkeypatch.setattr(channelstyle, "cached_videos", lambda: {"videos": []})
    monkeypatch.setattr(channelstyle, "active", lambda: None)


@pytest.mark.parametrize("lang", ["tr", "en"])
def test_every_option_follows_the_modern_rules(lang, no_channel):
    """Safe titles only (no AI): every event / moment, with and without a champion."""
    for keys in EVENTS:
        for mo in MOMENTS:
            for champ in ("Viktor", None):
                facts = {"events": [{"key": k} for k in keys]}
                opts = [o["text"] for o in options.build([], facts=facts, moment=mo, lang=lang, champion=champ)]
                assert len(opts) == 3 and len(set(opts)) == 3, (keys, mo, opts)
                for t in opts:
                    assert not modern.problems(t, lang), (t, modern.problems(t, lang))
                    assert not natural.asks_viewer(t, lang)
                assert any(modern.length(t) <= modern.SHORT_MAX for t in opts), opts


def test_three_shapes_champion_and_event_first(no_channel):
    opts = [o["text"] for o in options.build([], facts={"events": [{"key": "lol_triplekill"}]}, moment="skill",
                                            lang="tr", champion="Viktor")]
    assert [modern.shape(t, "tr") for t in opts][:2] == ["short", "curious"] and modern.voice(opts[2], "tr")
    assert opts[0].startswith("Viktor") and "triple" in opts[0].lower()
    en = [o["text"] for o in options.build([], facts={"events": [{"key": "lol_baron_steal"}]}, moment="exciting",
                                          lang="en")]
    assert all("baron" in t.lower() for t in en)  # the event, never a made-up one
    assert not any(ch.isdigit() for t in opts + en for ch in t)  # no invented numbers


def test_old_style_ai_titles_are_reformed_or_dropped(no_channel):
    ai = [{"text": "BARON SAVAŞI KIZIŞTI! ABİ BU NEYDİ?! 👀🔥", "score": 0.95},
          {"text": "EKİPTE ORTALIK KARIŞTI! 😂💀", "score": 0.9},
          {"text": "VIKTOR İLE PENTAKILL ATTIM! KİMSE KAÇAMADI! 🔥😱", "score": 0.85},
          {"text": "VIKTOR İLE PENTAKILL! 🔥😱", "score": 0.8}]
    opts = [o["text"] for o in options.build(ai, facts={"events": [{"key": "lol_pentakill"}]}, moment="skill",
                                            lang="tr", champion="Viktor")]
    assert not any("kızıştı" in t.lower() or "ortalık" in t.lower() for t in opts)  # clichés never come back
    assert "Viktor ile PENTAKILL!" in opts  # same words, today's form (one key word in capitals, no emoji)
    for t in opts:
        assert not modern.problems(t, "tr"), t


def test_clichés_are_caught_in_every_language():
    for lang, phrase in {"tr": "Ortalık karıştı", "en": "All hell broke loose", "es": "Se armó la gorda",
                         "de": "Komplett eskaliert", "fr": "Ça part en vrille", "ru": "Полный хаос",
                         "pl": "Totalny chaos", "hu": "Teljes káosz", "pt": "Caos total", "ar": "فوضى كاملة",
                         "zh": "直接炸锅了", "ja": "完全にカオス"}.items():
        assert natural.hype(phrase, lang), lang
    for t in ("Kule altında kavga çıktı", "Efsane an!", "İnanılmaz bir oyun", "Şok oldum"):
        assert natural.hype(t, "tr"), t


def test_one_word_in_capitals():
    r = profiles.modern({"case": "upper", "emoji_max": 2}, "tr")
    assert natural.tidy("VIKTOR İLE PENTAKILL ATTIM! 🔥😱", "tr", r, {"viktor"}) == "Viktor ile PENTAKILL attım! 🔥"
    assert natural.tidy("Viktor ile PENTAKILL ATTIM BARONU da ALDIK", "tr", r, {"viktor"}) == \
        "Viktor ile PENTAKILL attım baronu da aldık"
    assert modern.caps_words("ACE attık, KDA 10/0 PENTAKILL") == ["PENTAKILL"]  # game terms are free


def test_app_uploads_never_count_as_the_creators_style(monkeypatch):
    """A1: 20 app uploads (ALL CAPS + 2 emojis) were measured as the creator's own Shorts."""
    mine = [{"id": f"own{i}", "title": f"Viktor ile {i} kill aldım", "format": "short", "description": ""}
            for i in range(9)]
    app = [{"id": f"app{i}", "title": f"VİKTOR İLE {i} KİLL! 🔥😱", "format": "short", "description": ""}
           for i in range(20)]
    monkeypatch.setattr(channelstyle, "applies", lambda lang: lang == "tr")
    monkeypatch.setattr(channelstyle, "cached_videos", lambda: {"videos": mine + app})
    monkeypatch.setattr(channelstyle, "active", lambda: None)
    assert profiles._rules("tr")["upper_share"] > 0.5  # before: the app's own titles win
    _app_posts([v["id"] for v in app])
    assert channelstyle.app_made_ids() == {v["id"] for v in app}
    m = profiles._rules("tr")
    assert m["source"] == "channel" and m["upper_share"] == 0 and m["emoji_max"] == 0
    assert len(channelstyle.own_videos(mine + app)) == 9
    # fewer than 8 of the creator's own Shorts left: the language profile decides
    monkeypatch.setattr(channelstyle, "cached_videos", lambda: {"videos": mine[:5] + app})
    assert profiles.rules("tr")["source"].startswith("profile")
    summary = channelstyle.analyze({"videos": [dict(v, kind="gaming", tags=[], views=10, published_at="2026-12-01T00:00:00Z")
                                               for v in mine[:5] + app]})
    assert summary["counts"]["total"] == 5


def test_app_uploads_leave_the_my_style_examples(monkeypatch):
    _app_posts(["abc123"])
    ex = [{"id": "ytabc123", "title": "APP TITLE! 🔥😱", "source": "channel"},
          {"id": "ytzzz", "title": "My own title", "source": "channel"}, {"id": "m1", "title": "typed", "source": "manual"}]
    assert [e["id"] for e in style._not_app_made(ex)] == ["ytzzz", "m1"]


def test_description_hashtags_two_or_three_plus_the_channel_tag():
    tags = platformtext.youtube_hashtags(["LeagueOfLegends", "Viktor", "Pentakill", "LoL", "Gaming"], "tr",
                                         channel=["Sharky"])
    assert tags[0] == "Sharky" and tags[-1] == "Shorts" and len(tags) - 2 == 3


def test_a_shared_clip_keeps_its_title_when_titles_are_written_again(monkeypatch):
    from sharkyclips import analyze
    from sharkyclips.web import state
    from sharkyclips.web import app as A
    from test_publishing import _client, _idle, _project, _wait
    from test_title_options import _card, _with_options

    project = _project("modern-shared", 1)
    _with_options(project)
    state.save_upload(project, "c01", {"video_id": "vidX", "url": "https://youtu.be/vidX", "title": "x"})
    monkeypatch.setattr(A, "llm_available", lambda: True)

    def fake_regen(project_, cid, **_kw):
        hl = read_json(project_.dir / "highlights.json")
        pub = hl["candidates"][0]["publish"]
        new = [{"text": f"Yeni fikir numarası {i}", "style": "safe"} for i in ("bir", "iki", "üç")]
        pub["titles"], pub["title_options"] = [o["text"] for o in new], new
        write_json_atomic(project_.dir / "highlights.json", hl)
        return pub

    monkeypatch.setattr(analyze, "regenerate_titles", fake_regen)
    with _client() as c:
        before = _card(c, project, "c01")["title"]
        c.post(f"/api/easy/clips/{project.id}/c01/titles-again")
        _wait(_idle, 60)
        card = _card(c, project, "c01")
        assert card["title"] == before  # the title it went out with stays
        assert card["title_choice"]["options"][0]["text"] == "Yeni fikir numarası bir"  # the new ones are offered


def test_a_name_only_heard_in_the_clip_never_becomes_my_champion(no_channel):
    """A5 (real clip): "Gragas bağırı lan" was heard, the player was Lissandra: never "Gragas ile ...". """
    heard = {"events": [], "terms": [{"term": "Gragas", "kind": "champion", "src": "said"}]}
    for lang in ("tr", "en"):
        for mo in MOMENTS:
            opts = [o["text"] for o in options.build([], facts=heard, moment=mo, lang=lang)]
            assert not any("gragas" in t.lower() for t in opts), (lang, mo, opts)
    own = {"events": [{"key": "lol_triplekill"}], "terms": [{"term": "Lissandra", "kind": "champion", "src": "game"}]}
    opts = [o["text"] for o in options.build([], facts=own, moment="skill", lang="tr")]
    assert any(t.startswith("Lissandra") for t in opts), opts


def test_clip_facts_mark_where_a_name_came_from():
    from sharkyclips.titles import banks

    bank = banks.get("lol")
    c = {"start": 0, "end": 10, "reasons": [{"t": 2, "code": "lol_triplekill", "value": "Lissandra"}]}
    tr = {"segments": [{"start": 1, "end": 4, "text": "Gragas bağırıyor kanka"}]}
    f = banks.clip_facts(bank, c, tr)
    src = {t["term"]: t["src"] for t in f["terms"]}
    assert src.get("Lissandra") == "game"
    assert src.get("Gragas", "said") == "said"


def test_review_findings_titles(monkeypatch, no_channel):
    """ALL CAPS chosen by the creator keeps real options; zh / ja keep their AI titles; capitals only on whole words."""
    ai = [{"text": "Viktor pentakill in mid lane", "score": 0.9}, {"text": "How did I survive that fight?", "score": 0.8},
          {"text": "I took all five with one ult in mid", "score": 0.7}]
    monkeypatch.setattr(profiles, "explicit_upper", lambda lang: True)
    opts = [o["text"] for o in options.build(ai, facts={"events": [{"key": "lol_pentakill"}]}, moment="skill", lang="en")]
    assert "VIKTOR PENTAKILL IN MID LANE" in opts and all(t == t.upper() for t in opts), opts
    monkeypatch.setattr(profiles, "explicit_upper", lambda lang: False)
    zh = [{"text": t, "score": 0.9 - i / 10} for i, t in enumerate(["我用薇古丝拿下五杀", "单杀对面中单", "为什么我会死在这里？"])]
    out = [o["text"] for o in options.build(zh, facts={"events": [{"key": "lol_pentakill"}]}, moment="skill", lang="zh")]
    assert "我用薇古丝拿下五杀" in out, out
    assert natural.limit_caps("BARONU çaldık, BARON bizim", "tr", 1) == "BARONU çaldık, Baron bizim"
    assert natural.limit_caps("PENTAKILL then another PENTA", "en", 1) == "PENTAKILL then another penta"


def test_a_line_really_said_leads_when_the_clip_has_no_event(no_channel):
    """Blind test round 4: the player's real words beat a plain line. Only lines the clip really has (said = the
    clearly heard lines), in normal case, as the voice option; option 1 when no game event is known."""
    opts = options.build([], facts={}, moment="funny", lang="tr", what="the team laughs",
                         said=["ATLAMA YOK, ZIPLAMA YOK!"])
    assert opts[0] == {"text": '"Atlama yok, zıplama yok!"', "style": "quote"}
    assert len(opts) == 3 and all(not modern.problems(o["text"], "tr") for o in opts)
    # nothing said clearly: no quote at all, and never one made up
    plain = options.build([], facts={}, moment="funny", lang="tr", what="the team laughs")
    assert not any(o["style"] == "quote" or '"' in o["text"] for o in plain)
    # a line too long for a title is left out (the 20-40 rule holds for quotes too)
    long = options.build([], facts={}, moment="funny", lang="tr",
                         said=["Bu bölgeye bu kadar yavaş gelirsek hiçbir şey alamayız arkadaşlar"])
    assert not any(o["style"] == "quote" for o in long)


def test_my_champion_with_the_event_leads_and_never_a_question(no_channel):
    facts = {"events": [{"key": "lol_triplekill"}], "terms": [{"term": "Lissandra", "src": "game"}]}
    opts = [o["text"] for o in options.build([], facts=facts, moment="exciting", lang="tr", champion="Lissandra",
                                             said=["Hadi gel buraya bakalım"])]
    assert opts[0].startswith("Lissandra") and not modern.curious(opts[0], "tr"), opts
    assert any(modern.length(t) <= modern.SHORT_MAX for t in opts)
    assert "üçü de gitti" not in " ".join(opts)  # the redundant line is gone
    # a game event: the event leads, the quote may still be one of the three
    en = [o["text"] for o in options.build([], facts=facts, moment="exciting", lang="en", champion="Lissandra")]
    assert "triple kill" in en[0].lower()


def test_a_death_keeps_its_own_honest_line_first(no_channel):
    """Rounds 4-5: a clearly heard but random line ("Turan mı ne demek?") must not push out the honest death line;
    real words lead only where the built-in lines know little (a laugh, "a moment"). The end dot goes."""
    opts = options.build([], facts={}, moment="fail", lang="tr", what="he dies", said=["Turan mı ne demek?"])
    assert opts[0]["style"] != "quote" and modern.voice(opts[0]["text"], "tr") is not None
    assert modern.weak_moment("funny") and modern.weak_moment("other") and not modern.weak_moment("fail")
    assert not modern.weak_moment("other", "two players argue about the gank")
    dot = options.build([], facts={}, moment="other", lang="tr", said=["Minyon yapamadım ya."])
    assert dot[0]["text"] == '"Minyon yapamadım ya"'

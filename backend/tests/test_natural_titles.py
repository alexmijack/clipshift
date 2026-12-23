"""1.2.104 natural titles: no clickbait in 12 languages, style profiles (channel first), one text per platform,
"Change titles" never repeats, the official installer's Google client gives one-click YouTube."""

from __future__ import annotations

import json

import pytest

from sharkyclips.titles import locales, natural, options, platformtext, profiles, quality, shortform

LANGS = profiles.LANGS


# ------------------------------------------------------------------ clickbait / AI tells


@pytest.mark.parametrize("lang", LANGS)
def test_every_language_has_its_lists(lang):
    for table in (natural.HYPE, natural.SOFT, natural.ASK, natural.DESC):
        assert table.get(lang), (lang, table is natural.HYPE)


@pytest.mark.parametrize("lang", LANGS)
def test_each_clickbait_phrase_is_found_in_any_case(lang):
    for ph in natural.HYPE[lang]:
        for text in (f"{ph} pentakill", f"{ph.upper()} PENTAKILL!", f"Ok {ph}"):
            assert natural.hype(text, lang), (lang, text)
            assert natural.problems(text, lang, "title")


def test_turkish_capitals_match():
    for t in ("İNANILMAZ PENTA", "INANILMAZ PENTA", "inanilmaz penta", "BU ANI KAÇIRMAYIN!"):
        assert natural.hype(t, "tr"), t
    assert not natural.hype("Baronu kaçırmadım", "tr") and not natural.hype("Viktor ile penta attım", "tr")


@pytest.mark.parametrize("lang", LANGS)
def test_options_never_offer_clickbait_or_viewer_questions(lang):
    bad = [{"text": natural.HYPE[lang][0] + " 1v5", "score": 0.99},
           {"text": natural.HYPE["en"][0] + " clutch", "score": 0.98}]
    ask = natural.ASK[lang][0].replace(r"\b", "").replace("¿?", "").replace(".*", " ").replace("\\?", "?")
    bad.append({"text": f"{ask} 1v5?", "score": 0.97})
    for facts in ({"events": [{"key": "lol_pentakill"}], "terms": []}, {}):
        opts = options.build(bad, facts=facts, moment="skill", lang=lang)
        assert len(opts) == 3
        for o in opts:
            assert not natural.hype(o["text"], lang) and not natural.asks_viewer(o["text"], lang), (lang, o)


@pytest.mark.parametrize("lang", LANGS)
def test_built_in_titles_are_clean_in_every_language(lang):
    """Safe / event / moment / last-resort titles: none of them is clickbait (they used to be)."""
    texts = [h for heads in locales.events(lang).values() for h in heads]
    texts += [h for heads in locales.moments(lang).values() for h in heads]
    if lang == "tr":
        texts += [h for d in (quality.EVENT_TITLES_TR, quality.MOMENT_TITLES_TR, quality.TAILS_TR) for v in d.values()
                  for h in (v if isinstance(v, list) else [v])]
    if lang == "en":
        texts += [h for d in (quality.EVENT_TITLES_EN, quality.MOMENT_TITLES_EN) for v in d.values() for h in v]
    for t in texts:
        assert not natural.hype(t, lang) and not natural.asks_viewer(t, lang), (lang, t)
    assert locales.generic(lang) == locales.CALM_OTHER[lang]


def test_tidy_takes_out_the_habits_but_keeps_the_meaning():
    r = {"case": "emphasis", "emoji_max": 1, "double_ok": False}
    assert natural.tidy("Jett clutch — 1v4 in overtime!! 😱💀🔥", "en", r) == "Jett clutch, 1v4 in overtime! 😱"
    assert natural.tidy("VIKTOR İLE PENTA ATTIM AMA YİNE KAYBETTİK?!", "tr", r, {"viktor"}) == \
        "VIKTOR ile PENTA attım ama yine kaybettik?"
    assert natural.tidy("ICH HABE DEN BARON GEKLAUT", "de", r) == "Ich habe den BARON geklaut"
    up = {"case": "upper", "emoji_max": 2, "double_ok": True}  # the creator's own ALL CAPS style stays
    assert natural.tidy("NASIL ÖLDÜM LAN?! 😱💀", "tr", up) == "NASIL ÖLDÜM LAN?! 😱💀"


def test_descriptions_without_template_sentences():
    assert natural.problems("In this video I hit a 1v4. Don't forget to like and subscribe!", "en", "description")
    assert natural.problems("Bu videoda baronu çaldık, abone olmayı unutmayın", "tr", "description")
    assert not natural.problems("Baronu son saniyede çaldım, takım inanamadı", "tr", "description")


# ------------------------------------------------------------------ style profiles


def test_profiles_exist_for_all_12_languages_with_sources_and_date():
    data = json.loads(profiles.DATA.read_text(encoding="utf-8"))
    assert data["collected"] and data["method"] and data["platforms_sources"]
    assert set(data["profiles"]) == set(LANGS)
    for lang, p in data["profiles"].items():
        assert p["titles"]["n"] >= 50, lang
        assert len(p["sources"]) >= 3 and all(s["url"].startswith("https://www.youtube.com/") for s in p["sources"]), lang
        assert {"length", "caps", "emoji", "hashtags_in_title", "ends", "marks"} <= set(p["titles"])
    # numbers and patterns only: no stored title of another creator
    assert "titles" not in json.dumps([p.get("sources") for p in data["profiles"].values()])


@pytest.mark.parametrize("lang", LANGS)
def test_rules_come_from_the_language_profile(lang, monkeypatch):
    monkeypatch.setattr(profiles, "_template_rules", lambda _l: None)
    monkeypatch.setattr(profiles, "_channel_stats", lambda _l: None)
    r = profiles.rules(lang)
    assert r["source"] == f"profile:{lang}"
    assert r["case"] == ("none" if lang in profiles.NO_CAPS else "emphasis")  # no whole-caps titles
    lo_min = 8 if lang in ("zh", "ja") else 15  # 1.2.122: zh / ja count characters (8-20)
    assert r["emoji_max"] <= 1 and lo_min <= r["len_lo"] < r["len_hi"] <= 70
    assert "STYLE" in profiles.prompt_block(lang)


def test_the_creators_channel_comes_first(monkeypatch):
    from sharkyclips import channelstyle

    monkeypatch.setattr(profiles, "_template_rules", lambda _l: None)
    vids = [{"title": f"VIKTOR İLE {n} KİLL ALDIM?! 😱🔥", "format": "short", "description": ""} for n in range(12)]
    monkeypatch.setattr(channelstyle, "applies", lambda lang: lang == "tr")
    monkeypatch.setattr(channelstyle, "cached_videos", lambda: {"videos": vids})
    monkeypatch.setattr(channelstyle, "active", lambda: None)
    m = profiles._rules("tr")  # what was measured: the creator writes ALL CAPS + 2 emojis + "?!"
    assert m["source"] == "channel" and m["case"] == "upper" and m["emoji_max"] == 2 and m["double_ok"]
    r = profiles.rules("tr")  # 1.2.122: the modern form still holds (only an explicit ALL CAPS choice keeps capitals)
    assert r["source"] == "channel" and r["case"] == "emphasis" and r["emoji_max"] == 1 and not r["double_ok"]
    assert (r["len_lo"], r["len_hi"]) == (20, 40)
    monkeypatch.setattr(channelstyle, "active", lambda: {"edits": {"case": {"short": "upper"}}})
    assert profiles.rules("tr")["case"] == "upper"  # the creator chose ALL CAPS on the Channel style screen
    monkeypatch.setattr(channelstyle, "active", lambda: None)
    assert profiles.rules("en")["source"] != "channel"  # another language: that language's profile
    monkeypatch.setattr(channelstyle, "cached_videos", lambda: {"videos": vids[:3]})
    assert profiles.rules("tr")["source"].startswith("profile")  # too few Shorts of the creator


def test_measure_counts_like_for_like():
    m = profiles.measure(["VIKTOR PENTA ATTI 😱", "Jett ACE in overtime", "calm one #shorts", "Why?! 😂😂😂"])
    assert m["n"] == 4 and m["caps"]["upper"] == 0.25 and m["caps"]["emphasis"] == 0.25
    assert m["emoji"]["three_plus"] == 0.25 and m["hashtags_in_title"]["share"] == 0.25 and m["marks"]["double_bang"] == 0.25


def test_shared_titles_follow_the_language_style(monkeypatch):
    monkeypatch.setattr(profiles, "_template_rules", lambda _l: None)
    monkeypatch.setattr(profiles, "_channel_stats", lambda _l: None)
    t = shortform.views_title("JETT ACE IN OVERTIME, INSANE 😱💀", "en")
    assert profiles.core(t) == "Jett ACE in overtime, insane" and len(profiles.emojis(t)) <= 1 and len(t) <= 100
    assert shortform.views_title("JETT ACE IN OVERTIME, INSANE 😱💀", "en") == t  # the same title, the same form
    zh = shortform.views_title("五杀！太离谱了 😂😂", "zh")
    assert zh.count("😂") <= 1 and profiles.core(zh) == "五杀！太离谱了"
    long = shortform.views_title("word " * 40, "tr")
    assert len(long) <= 100


def test_forms_follow_the_measured_spread():
    """Real channels mix forms; uniform ones were the clearest AI tell of the blind test (1.2.104)."""
    r = {"case": "emphasis", "emoji_max": 2, "double_ok": True, "upper_share": 0.4, "emoji_none": 0.25,
         "emoji_two": 0.3, "hashtags_in_title": 0.4}
    outs = [natural.vary(f"VIKTOR İLE {n}. KILL ALDIM 💀😂", "tr", r, {"viktor"}, platform="youtube") for n in range(400)]
    up = sum(profiles.caps_kind(o) == "upper" for o in outs) / len(outs)
    none = sum(not profiles.emojis(o) for o in outs) / len(outs)
    shorts = sum(o.endswith("#Shorts") for o in outs) / len(outs)
    assert abs(up - 0.4) < 0.08 and abs(none - 0.25) < 0.08 and abs(shorts - 0.4) < 0.08, (up, none, shorts)
    assert all("Vİktor" not in o and "VİKTOR" not in o for o in outs)


# ------------------------------------------------------------------ one text per platform


@pytest.mark.parametrize("lang", LANGS)
def test_platform_limits(lang):
    tags = ["LeagueOfLegends", "Pentakill", "fyp", "viral", "Shorts", "Jinx", "ADC", "LoLClips", "Gaming", "foryou",
            "ranked", "outplay", "x1", "x2", "x3", "x4", "x5", "x6", "x7"]
    yt = platformtext.youtube_hashtags(tags, lang, ["#mychannel"])
    assert yt[0] == "mychannel" and yt[-1] == "Shorts" and 4 <= len(yt) <= 6 and len(yt) <= 15
    assert not {"fyp", "viral", "foryou"} & {t.casefold() for t in yt}
    for plat, hi in (("tiktok", 5), ("reels", 5)):
        st = platformtext.social_hashtags(["mychannel", *tags], plat, lang)
        assert 3 <= len(st) <= hi and st[0] == "mychannel"
        assert not {"fyp", "viral", "foryou", "shorts"} & {t.casefold() for t in st}
        body = platformtext.social_body("A" * 120, "I stole baron with Jinx in the last second, then we ended", 60, plat, lang)
        first = body.split("\n")[0]
        assert len(first) <= 80


def test_tiktok_caption_hook_first_and_short():
    from sharkyclips import platforms as PF

    cap = PF.caption("tiktok", "Stole baron with one HP left", "I had one HP and still smited it. Team went quiet.",
                     ["mychannel", "LeagueOfLegends", "fyp", "BaronSteal", "Jinx", "viral", "LoL", "Gaming", "x"],
                     lang="en", natural=True)
    lines = cap.split("\n")
    tags = [w for w in cap.split() if w.startswith("#")]
    assert lines[0] == "Stole baron with one HP left" and 3 <= len(tags) <= 5
    assert "#fyp" not in cap and "#viral" not in cap and len(cap) <= 170


# ------------------------------------------------------------------ "Change titles"


def test_change_titles_never_repeats_what_was_shown():
    facts = {"events": [{"key": "lol_pentakill"}], "terms": [{"term": "Viktor", "kind": "champions"}]}
    pub: dict = {}
    shown: list[str] = []
    for _round in range(4):
        ideas = [["Viktor penta in mid lane", "Ult first then flash", "Two shots and they were gone"],
                 ["Five kills before baron", "My team was already dead", "Took the whole fight alone"],
                 ["Last second ult saved it", "Caught them in the river", "Played it slow this time"],
                 ["Zhonya timing was perfect", "One combo, five names", "Clean fight at dragon"]][_round]
        ai = [{"text": t, "score": 0.9 - k / 10} for k, t in enumerate(ideas)]
        ai += [{"text": t, "score": 0.95} for t in shown[:3]]  # the AI repeats old ones: they must not come back
        opts = options.build(ai, facts=facts, moment="skill", lang="en", seen=options.seen_of(pub))
        texts = [o["text"] for o in opts]
        assert len(texts) == 3 and not set(texts) & set(shown), (texts, shown)
        pub["title_options"] = opts
        options.remember(pub)
        shown += texts
    assert len(options.seen_of(pub)) == len(set(shown))


def test_three_options_have_different_shapes_when_possible():
    from sharkyclips.titles import modern

    ai = [{"text": "Viktor pentakill in mid lane", "score": 0.9}, {"text": "Viktor pentakill in the river", "score": 0.85},
          {"text": "How did I survive that fight?", "score": 0.8},
          {"text": "I took all five with one ult in mid", "score": 0.7}]
    opts = options.build(ai, lang="en")
    assert [modern.shape(o["text"], "en") for o in opts] == ["short", "curious", "voice"]
    assert opts[0]["text"] == "Viktor pentakill in mid lane"  # the editor's best of each shape


# ------------------------------------------------------------------ one-click YouTube (official installer)


def test_official_installer_client_gives_one_click(monkeypatch, tmp_path):
    from sharkyclips import youtube

    monkeypatch.delenv("SHARKYCLIPS_SHARED_CLIENT")
    monkeypatch.setenv("SHARKYCLIPS_HOME", str(tmp_path / "home"))
    builtin = tmp_path / "builtin_google_client.json"
    monkeypatch.setattr(youtube, "builtin_path", lambda: builtin)
    assert youtube.shared_path() == tmp_path / "home" / "google_client.json" and not youtube.status()["ready"]
    builtin.write_text(json.dumps({"installed": {
        "client_id": "123-abc.apps.googleusercontent.com", "client_secret": "s3cret", "project_id": "sharkyclips",
        "redirect_uris": ["http://localhost"]}}), encoding="utf-8")
    assert youtube.shared_path() == builtin
    st = youtube.status()
    assert st["ready"] and st["mode"] == "shared"  # Connect -> Google -> Allow, no own Google project
    mine = tmp_path / "home" / "google_client.json"  # a client in the settings folder still wins
    mine.parent.mkdir(parents=True, exist_ok=True)
    mine.write_text(builtin.read_text(encoding="utf-8"), encoding="utf-8")
    assert youtube.shared_path() == mine


def test_installer_builds_the_client_only_from_the_ci_secret(monkeypatch, tmp_path):
    import importlib.util
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("build_installer_t", root / "installer" / "windows" / "build_installer.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_installer_t"] = mod
    spec.loader.exec_module(mod)
    stage = tmp_path / "stage"
    (stage / "backend" / "sharkyclips").mkdir(parents=True)
    monkeypatch.delenv("SHARKYCLIPS_GOOGLE_CLIENT_JSON", raising=False)
    mod.add_google_client(stage)
    assert not (stage / "backend" / "sharkyclips" / mod.GOOGLE_BUILTIN).exists()
    monkeypatch.setenv("SHARKYCLIPS_GOOGLE_CLIENT_JSON", json.dumps({"installed": {
        "client_id": "1-x.apps.googleusercontent.com", "client_secret": "GOC" "SPX-abcdefghijklmnop"}}))
    mod.add_google_client(stage)
    assert (stage / "backend" / "sharkyclips" / mod.GOOGLE_BUILTIN).is_file()
    monkeypatch.setenv("SHARKYCLIPS_GOOGLE_CLIENT_JSON", json.dumps({"client_id": "nope"}))
    with pytest.raises(SystemExit):
        mod.add_google_client(stage)
    root_repo = root / "backend" / "sharkyclips" / mod.GOOGLE_BUILTIN
    assert not root_repo.exists()  # never in the repo


def test_turkish_capitals_keep_turkish_words_turkish():
    """Blind test round 2: "BIR ANDA", "EKIP" (plain I) gave the app away; English names keep the plain I."""
    rules = {"upper_share": 1.0, "case": "emphasis", "emoji_none": 1.0, "emoji_max": 2}
    assert natural.vary("Bir anda öldüm!", "tr", rules) == "BİR ANDA ÖLDÜM!"
    out = natural.vary("Lucian ile komik bir an! Ekip gülmekten öldü!", "tr", rules)
    assert "LUCIAN" in out and "EKİP" in out and "BİR AN" in out


def test_fallback_tails_differ_between_clips():
    from sharkyclips.titles import quality as Q

    facts = {"events": [{"kind": "lol_doublekill"}]}
    firsts = {Q.safe_titles(facts, "skill", "tr", n=6, what=w, champion="Viktor")[0]
              for w in ("A double kill in lane", "He kills two enemies", "Two kills near baron pit",
                        "Kills the jungler and the mid", "Gets a double kill under tower")}
    tails = {t.split("! ", 1)[1] for t in firsts if "! " in t}
    assert len(tails) >= 2 or len(firsts) >= 2, firsts

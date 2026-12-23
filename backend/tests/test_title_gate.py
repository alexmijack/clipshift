"""1.2.84 title quality gate: dictionary check (hunspell-tr + game terms + caption words), quotes only from
clearly heard lines (Whisper word probabilities), no censored words, event titles as the safe fallback,
3-5 clip-specific hashtags, the channel's most viewed titles as style examples."""

from __future__ import annotations

import json
import re
import shutil

import pytest

from sharkyclips import analyze, channelstyle, config
from sharkyclips.titles import quality as Q
from sharkyclips.titles import style as S
from sharkyclips.titles import trdict

# titles the 1.2.83 analysis really wrote for the owner's clips (the bug report)
BAD_1283 = [
    '"ZAYR* ZAYR* ZAYR*" DEDİ VE PENTA\'YI ATTI!',
    '"DİKA SİZLİĞİMİ ÖLDÜM." İNANMIYOR MUDUR?!',
    '"OR*SPU\'NUN ÇÖZÜYOR SENİ" DEDİ VE ÖLDÜ!',
    "KULUZELE DİVE OLDU LAN! SHUTDOWN PATLATTI!",
    '"AĞILACAĞIZ BURAYI YA" DEDİ, SONRA NEREYE GİTTİN?!',
]
PENTA_FACTS = {"events": [{"key": "lol_pentakill", "label": "Pentakill", "hashtags": ["#pentakill"]}],
               "terms": [{"term": "Viktor", "kind": "champions"}]}


def _w(word, start, prob):
    return {"word": " " + word, "start": start, "end": start + 0.3, "probability": prob}


def _transcript(*lines):
    """lines: [(start, [(word, prob), ...]), ...] -> a Whisper-like transcript with word probabilities."""
    segs = []
    for i, (t0, words) in enumerate(lines):
        ws = [_w(w, t0 + k * 0.35, p) for k, (w, p) in enumerate(words)]
        segs.append({"id": i, "start": t0, "end": ws[-1]["end"], "text": " ".join(w for w, _p in words), "words": ws})
    return {"language": "tr", "segments": segs}


CLEAR = [("Bunu", 0.97), ("biz", 0.95), ("almadık", 0.91), ("oğlum.", 0.93)]
MISHEARD = [("Dika", 0.93), ("sizliğimi", 0.88), ("öldüm.", 0.9)]   # Whisper sure, words wrong
MUMBLED = [("Gelsen", 0.88), ("Arda.", 0.53)]                         # one word unclear
STUTTER = [("Zayrı", 0.92), ("zayrı", 0.94), ("zayrı.", 0.95)]
SWEAR = [("Ya", 0.95), ("amana", 0.94), ("kolum.", 0.9)]
MIDDLE = [("ediyorum", 0.9), ("şirketin", 0.95), ("oyunu", 0.96), ("ya.", 0.9)]


@pytest.fixture()
def allowed():
    return Q.project_allowed("lol", "tr")


# ------------------------------------------------------------------ dictionary


def test_turkish_dictionary_is_bundled_and_small_enough():
    assert trdict.available() and trdict.DICT_FILE.stat().st_size < 8_000_000
    for w in ("öldüm", "KAZANDIK", "baronu", "çaldık", "İNANILMAZ", "ekibim", "kanka"):
        assert trdict.known(w), w
    for w in ("zayrı", "dika", "kulüzele", "ağılacağız", "taşıyom", "hiçbahanedeğil"):
        assert not trdict.known(w), w
    assert trdict.words('"ZAYR* ZAYR*" DEDİ VE PENTA\'YI ATTI! S*KTİR') == ["DEDİ", "VE", "PENTA", "ATTI"]


def test_every_title_word_is_a_dictionary_word_a_game_term_or_a_caption_word(allowed):
    assert not Q.problems("VIKTOR İLE PENTA ATTIM, EKİP ŞOKTA!", lang="tr", allowed=allowed, reliable=[])
    assert not Q.problems("ULTİ ATTIM, GANK YEDİM!", lang="tr", allowed=allowed, reliable=[])
    errs = Q.problems("KULUZELE DİVE OLDU LAN!", lang="tr", allowed=allowed, reliable=[])
    assert any("not standard" in e and "KULUZELE" in e for e in errs)
    assert any("not standard" in e for e in Q.problems("NOLDU KANKA BU?!", lang="tr", allowed=allowed, reliable=[]))
    # Settings -> Caption words: the creator's own word counts
    assert Q.problems("ŞAKŞAKO GELDİ!", lang="tr", allowed=allowed, reliable=[])
    config.update(caption_vocab={"lol": ["Şakşako"]})
    try:
        assert not Q.problems("ŞAKŞAKO GELDİ!", lang="tr", allowed=Q.project_allowed("lol", "tr"), reliable=[])
    finally:
        config.update(caption_vocab={})


# ------------------------------------------------------------------ quotes


def test_only_clearly_heard_meaningful_lines_can_be_quoted(allowed):
    tr = _transcript((0, CLEAR), (3, MISHEARD), (6, MUMBLED), (9, STUTTER), (12, SWEAR), (15, MIDDLE))
    assert Q.reliable_lines(tr, 0, 20, "tr", allowed) == ["Bunu biz almadık oğlum."]
    # a transcript without word probabilities: nothing may be quoted
    plain = {"segments": [{"start": 0, "end": 2, "text": "Bunu biz almadık oğlum.", "words": []}]}
    assert Q.reliable_lines(plain, 0, 5, "tr", allowed) == []


def test_quote_titles_need_a_clearly_heard_line(allowed):
    rel = ["Bunu biz almadık oğlum."]
    assert not Q.problems('"BUNU BİZ ALMADIK OĞLUM!" BARON GİTTİ!', lang="tr", allowed=allowed, reliable=rel)
    errs = Q.problems('"GELSEN ARDA!" DEDİ VE KAZANDIK!', lang="tr", allowed=allowed, reliable=rel)
    assert any("not clearly heard" in e for e in errs)
    errs = Q.problems('"BUNU BİZ ALMADIK" DEDİ!', lang="tr", allowed=allowed, reliable=[])
    assert any("no quotes for this clip" in e for e in errs)


def test_a_censored_word_kills_the_title(allowed):
    for t in ('"ZAYR* ZAYR* ZAYR*" DEDİ VE PENTA\'YI ATTI!', "S*KTİR, YİNE ÖLDÜM!", '"AM*NA" DEDİ!'):
        assert any("censored" in e for e in Q.problems(t, lang="tr", allowed=allowed, reliable=["Ya ne"])), t


def test_unquoted_words_whisper_did_not_hear_clearly_are_rejected(allowed):
    tr = _transcript((0, MUMBLED))
    doubtful = Q.doubtful_words(tr, 0, 3)
    assert "arda" in doubtful
    errs = Q.problems("SONDA KAZANDIK! GELSEN ARDA!", lang="tr", allowed=allowed, reliable=[], doubtful=doubtful)
    assert any("did not hear clearly" in e for e in errs)


def test_every_1_2_83_bad_title_is_rejected(allowed):
    for t in BAD_1283:
        assert Q.problems(t, lang="tr", allowed=allowed, reliable=[]), t


# ------------------------------------------------------------------ safe titles


def test_safe_titles_tell_the_event_in_correct_turkish(allowed):
    t = Q.safe_titles(PENTA_FACTS, "skill", "tr")
    assert t[0] == "VIKTOR İLE PENTAKILL ATTIM!" and len(t) == 3
    for x in t + Q.safe_titles({"events": [], "terms": []}, "fail", "tr") + Q.safe_titles(
            {"events": [{"key": "lol_baron_steal"}], "terms": []}, "exciting", "tr"):
        assert not Q.problems(x, lang="tr", allowed=allowed, reliable=[]), x
        assert "{c}" not in x and '"' not in x


class BadModel:
    """Always answers with misheard quotes / censored words; the proofreader keeps everything."""

    def __init__(self, titles):
        self.titles, self.calls, self.prompts = titles, 0, []

    def json(self, system, prompt, schema, **kw):
        self.calls += 1
        self.prompts.append(prompt)
        props = schema.get("properties", {})
        if "keep" in json.dumps(props.get("titles", {})):
            return {"titles": []}
        return {"titles": [{"kind": "quote", "text": t} for t in self.titles]}


def _write(model, reliable, facts=PENTA_FACTS, allowed=None):
    p = S.sample()
    return S.write_titles(
        model, p, system="", context="", lang="tr", lang_label="Turkish", fmt="short", gid="lol",
        game_name="League of Legends", what_happens="A pentakill with Viktor", facts="", clip_text="Bunu biz almadık oğlum.",
        glossary=None, used_titles=[], too_similar=analyze.too_similar, forbidden=analyze._forbidden("lol"),
        moment="skill", liked=[], n_out=3, remember_choice=False, reliable=reliable, doubtful=set(),
        quality_allowed=allowed if allowed is not None else Q.project_allowed("lol", "tr"), facts_dict=facts)


def test_three_failed_rounds_fall_back_to_event_titles():
    m = BadModel(['"Zayr* zayr* zayr*" dedi ve penta attı! 🔥😱', '"Dika sizliğimi öldüm" inanmıyor! 😱😂'])
    tw = _write(m, reliable=[])
    assert tw["checks"]["rounds"] == 3 and tw["checks"]["safe"] == 3
    assert [t["style"] for t in tw["titles"]] == ["safe"] * 3
    assert tw["titles"][0]["text"].startswith("VIKTOR İLE PENTAKILL ATTIM!")
    assert "NO quote titles" in m.prompts[0] and "REMEMBER: no double quotes" in m.prompts[0]


def test_a_clearly_heard_quote_is_still_used():
    m = BadModel(['"Bunu biz almadık oğlum!" Baron gitti! 😱💀'])
    tw = _write(m, reliable=["Bunu biz almadık oğlum."])
    assert S.quote_of(tw["titles"][0]["text"]) and tw["titles"][0]["style"] == "quote"
    assert 'The ONLY lines you may quote' in m.prompts[0] and '"Bunu biz almadık oğlum."' in m.prompts[0]


# ------------------------------------------------------------------ hashtags


def test_each_clip_gets_3_to_5_hashtags_of_its_own():
    a = Q.clip_hashtags(game_tag="#LeagueOfLegends", facts=PENTA_FACTS, channel_tags=["#UtkuAlsirr"])
    assert a == ["#UtkuAlsirr", "#LeagueOfLegends", "#Viktor", "#Pentakill"]
    b = Q.clip_hashtags(game_tag="#LeagueOfLegends", channel_tags=["#UtkuAlsirr"], project_title="adc cassi sup",
                        facts={"events": [{"key": "lol_baron_steal", "hashtags": ["#baronsteal"]}],
                               "terms": [{"term": "Cassiopeia", "kind": "champions"}]})
    assert b == ["#UtkuAlsirr", "#LeagueOfLegends", "#Cassiopeia", "#Baronsteal"]
    c = Q.clip_hashtags(game_tag="#LeagueOfLegends", channel_tags=["#UtkuAlsirr"], project_title="camille sup",
                        facts={"events": [], "terms": []})
    assert 2 <= len(c) <= 5 and "#Support" in c
    for h in (a, b, c):
        assert 3 <= len(h) <= 5 or h is c
        assert not {x.lower() for x in h} & Q.GENERIC_TAGS
    assert a != b


# ------------------------------------------------------------------ channel style examples


@pytest.fixture()
def channel_videos():
    vids = [{"id": f"v{i}", "title": f"BAŞLIK NUMARA {i} ÇOK GÜZEL! 🔥 #Shorts", "views": i * 100, "format": "short"}
            for i in range(1, 15)]
    vids.append({"id": "lv", "title": "UZUN VİDEO BAŞLIĞI BURADA", "views": 99999, "format": "long"})
    channelstyle._write("channel_videos.json", {"version": 1, "videos": vids})
    yield
    shutil.rmtree(channelstyle._path("channel_videos.json").parent, ignore_errors=True)


def test_the_channel_most_viewed_real_titles_are_the_style_examples(channel_videos):
    top = S.channel_top_titles("short")
    assert len(top) == 10 and top[0] == "BAŞLIK NUMARA 14 ÇOK GÜZEL! 🔥" and "#Shorts" not in top[0]
    assert "UZUN VİDEO BAŞLIĞI BURADA" not in top
    block = S.examples_block(S.sample(), "lol", "short", {}, [])
    assert "STYLE ONLY" in block and "NEVER copy" in block and block.count("BAŞLIK NUMARA") == 10
    # copying one of them is rejected like copying any example
    m = BadModel(["Başlık numara 14 çok güzel! 🔥😱"])
    tw = _write(m, reliable=[])
    assert all("NUMARA 14" not in t["text"] for t in tw["titles"])


def test_a_long_title_is_rejected():
    errs = Q.problems("BU ÇOK UZUN BİR BAŞLIK OLDU AMA YİNE DE HER KELİMESİ GERÇEK! 😂", lang="tr",
                      allowed=set(), reliable=[])
    assert any("too long" in e for e in errs), errs
    assert not any("too long" in e for e in Q.problems("BARONU ALAMADIK! 😂 #Shorts", lang="tr", allowed=set(),
                                                       reliable=[]))


def test_retention_limits_for_titles_and_cover_text():
    """1.2.109: a title reads in 4-7 words, the cover text in at most 4."""
    assert Q.MAX_TITLE_WORDS == 7 and Q.MAX_COVER_WORDS == 4
    assert Q.cover_words("ЭТО ОЧЕНЬ ДЛИННЫЙ ТЕКСТ ДЛЯ ОБЛОЖКИ") == "ЭТО ОЧЕНЬ ДЛИННЫЙ ТЕКСТ"
    assert Q.cover_words("  a   b c d e  ") == "a b c d"
    errs = Q.problems("ОДИН ДВА ТРИ ЧЕТЫРЕ ПЯТЬ ШЕСТЬ СЕМЬ ВОСЕМЬ", lang="ru", allowed=set(), reliable=[])
    assert any("too long" in e and "8 words" in e for e in errs), errs


def test_safe_titles_follow_what_happens_and_the_project_champion():
    t = Q.safe_titles({}, "fail", "tr", n=3, what="The team tries to take baron but the enemy steals it")
    assert t[0] in ("BARONU ALAMADIK!", "BARON ELİMİZDEN GİTTİ!")  # 1.2.104: drawn per clip
    t = Q.safe_titles({}, None, "tr", n=4, what="He gets killed under the tower", champion="Camille")
    assert t[0] in ("KULE BENİ VURDU!", "KULE ALTINDA KAOS!") and any("CAMILLE" in x for x in t)
    for x in t:
        assert not Q.problems(x, lang="tr", allowed=Q.allowed_words(["Camille"]), reliable=[]), x


def test_champion_from_the_project_title():
    assert Q.champion_in("viktor penta", "lol") == "Viktor"
    assert Q.champion_in("adc cassi sup nati", "lol") == "Cassiopeia"
    assert Q.champion_in("my stream", "lol") is None
    assert Q.champion_in("viktor penta", None) is None


class _Judge:
    def __init__(self, verdicts=None, fail=False):
        self.verdicts, self.fail, self.prompts = verdicts or {}, fail, []

    def json(self, system, prompt, schema, **kw):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("model gone")
        return {"results": [{"n": n, "ok": ok} for n, ok in self.verdicts.items()]}


def test_the_editor_drops_what_it_marks_bad_and_never_blocks_on_errors():
    titles = ["BARONU ALAMADIK! 😂 #Shorts", "AĞIR FİYAT ÖDENDİK! 💀 #Shorts"]
    m = _Judge({1: True, 2: False})
    assert Q.judge(m, titles, "tr") == [True, False]
    assert "#Shorts" not in m.prompts[0] and "😂" not in m.prompts[0]
    assert Q.judge(_Judge(fail=True), titles, "tr") == [True, True]
    assert Q.judge(_Judge({1: False, 2: False}), titles, "en") == [True, True]  # Turkish only
    assert Q.judge(None, titles, "tr") == [True, True]


def test_ethnic_words_are_never_in_a_title():
    errs = Q.problems('"ARAP DEDİM DİYE Mİ?" 😂', lang="tr", allowed=set(), reliable=None)
    assert any("ethnic" in e for e in errs), errs
    for ok in ["TAKIMI KURTARDIM! 😂", "LAZIM OLAN KILL GELDİ!", "LAZERLE VURDU!"]:
        assert not any("ethnic" in e for e in Q.problems(ok, lang="tr", allowed=set(), reliable=None)), ok


def test_misheard_transcript_words_are_not_allowed_words():
    from sharkyclips.titles import glossary

    tr = {"segments": [{"start": 0, "end": 4, "text": "Memir geldi. Memir yine geldi kanka.",
                        "words": [{"word": w, "start": i * 0.4, "end": i * 0.4 + 0.3, "probability": 0.95}
                                  for i, w in enumerate("Memir geldi. Memir yine geldi kanka.".split())]}]}
    gl = glossary.build(tr, "tr")
    assert "memir" in gl.allowed  # the glossary knows the transcript's words...
    q = analyze.quality_inputs(tr, {"start": 0, "end": 4}, "tr", "lol", gl, {})
    assert "memir" not in q["allowed"]  # ...but the title gate does not take them as real words
    assert Q.unknown_words("MEMİR'DEN ALDIM MI?!", "tr", q["allowed"]) == ["MEMİR"]


def test_game_term_with_a_suffix_is_known():
    al = Q.project_allowed("lol", "tr")
    assert not Q.unknown_words("ULTİYİ ATAMADIM, PENTAYA GİTTİM!", "tr", al)
    assert Q.unknown_words("PENTAYI ATTIM AMA NE DENECEZ?!", "tr", al) == ["DENECEZ"]


# ------------------------------------------------------------------ 1.2.84: scoring editor, varied safe titles


class _Scorer(BadModel):
    """Writes the given titles; the editor's yes-probability per title core comes from `scores`."""

    def __init__(self, titles, scores, logprobs=True):
        super().__init__(titles)
        self.scores, self.asked = scores, []
        if not logprobs:
            self.yes_prob = lambda *a, **k: None

    def yes_prob(self, system, prompt, yes, no):
        self.asked.append(prompt)
        return next((v for k, v in self.scores.items() if k in prompt), 0.0)


def test_the_editor_scores_and_only_the_best_title_over_the_threshold_leads():
    m = _Scorer(["Baronu alamadık! 😂💀", "Kule beni vurdu! 💀😂", "Bir anda öldüm lan! 😭💀"],
                {"BARONU": 0.62, "KULE": 0.97, "BİR ANDA": 0.10})
    tw = _write(m, reliable=[])
    first = tw["titles"][0]
    assert first["text"].startswith("KULE BENİ VURDU!") and first["score"] == 0.97
    texts = [t["text"] for t in tw["titles"]]
    assert not any(t.startswith("BİR ANDA ÖLDÜM LAN") for t in texts)  # under the threshold: never used
    assert any(r.get("score") == 0.1 for r in tw["checks"]["rejected"])
    assert "😂" not in m.asked[0] and "#Shorts" not in m.asked[0]  # the editor reads the words only


def test_no_title_over_the_threshold_gives_a_safe_title():
    m = _Scorer(["Ağır fiyat ödendik! 😱🔥", "Kapanış iyi yardı mı? 😂💀"], {"AĞIR": 0.4, "KAPANIŞ": 0.2})
    tw = _write(m, reliable=[])
    assert tw["titles"][0]["style"] == "safe" and tw["checks"]["safe"] >= 1
    assert all("AĞIR FİYAT" not in t["text"] for t in tw["titles"])


def test_scores_fall_back_to_the_yes_no_editor_without_logprobs_and_stay_turkish_only():
    titles = ["BARONU ALAMADIK! 😂", "AĞIR FİYAT ÖDENDİK! 💀"]

    class Old(_Judge):
        def yes_prob(self, *a, **k):
            return None

    assert Q.score(Old({1: True, 2: False}), titles, "tr") == [1.0, 0.0]
    s = Q.score(_Scorer([], {"BARONU": 0.9}), titles, "tr")
    assert abs(s[0] - 0.9) < 1e-6 and s[1] < 1e-4  # three questions, same answer: the same score
    m = _Scorer([], {"BARONU": 0.9})
    Q.score(m, titles[:1], "tr")
    assert len(m.asked) == len(Q.SCORE_PROMPTS) == 3
    assert Q.score(_Scorer([], {}), titles, "en") == [1.0, 1.0]
    assert Q.score(None, titles, "tr") == [1.0, 1.0]


def test_safe_titles_of_one_stream_do_not_repeat(allowed):
    moments = ["fail", "fail", "fail", "funny", "skill", "fail", "exciting", "other", "fail", "rage"]
    used, firsts = [], []
    al = allowed | Q.allowed_words(["Viktor"])
    for k, mo in enumerate(moments):
        facts = PENTA_FACTS if k == 4 else {"events": [], "terms": []}
        t = Q.safe_titles(facts, mo, "tr", n=3, champion="Viktor", used=used,
                          style_words=["DOMİNE ETTİK", "MAHVETTİK"])
        title = f"{t[0]} {Q.emojis_for(facts, mo, len(used))}"
        for x in t:
            assert not Q.problems(x, lang="tr", allowed=al, reliable=[]), x
            assert x == x.upper().replace("i̇", "İ") or x.isupper(), x
        firsts.append(t[0])
        used += [title]
    heads = [re.split(r"[!?]", f)[0] for f in firsts]
    assert len(set(heads)) == len(heads), firsts  # ten clips, ten different heads
    assert len({len(re.findall(r"[!?]", f)) > 1 for f in firsts}) == 2  # one- and two-part titles both appear
    assert len(set(Q.emojis_for({}, "fail", k) for k in range(4))) == 4


def test_a_tail_never_claims_what_the_detection_did_not_see():
    # no detected event: no "we dominated" tail, even when the channel likes those words
    t = Q.safe_titles({"events": [], "terms": []}, "exciting", "tr", n=12, used=["X"],
                      style_words=["DOMİNE ETTİK", "MAHVETTİK"])
    assert not any("DOMİNE" in x or "MAHVETTİK" in x for x in t)
    t = Q.safe_titles(PENTA_FACTS, "skill", "tr", n=12, used=["X"], style_words=["DOMİNE ETTİK"])
    assert any("MAÇI DOMİNE ETTİK!" in x for x in t)
    w = Q.safe_titles({"events": [{"key": "lol_victory"}]}, None, "tr", n=12, used=["X"])
    assert not any(x.count("MAÇ") > 1 for x in w), w  # "MAÇI KAZANDIK! MAÇI DA KAZANDIK!"


def test_a_name_with_an_apostrophe_suffix_is_rejected_outside_quotes(allowed):
    al = allowed | Q.allowed_words(["Ahri", "Viktor"])
    for t in ["VIKTOR GÜCÜYLE AHRI'Yİ ATTIK!", "VIKTOR'DAN SÜRPRİZ SHUTDOWN!", "BU KADAR SÜRPRİZ Mİ PENTA'SI?!"]:
        assert any("apostrophe" in e for e in Q.problems(t, lang="tr", allowed=al, reliable=None)), t
    for t in ["4'TE 4 ATTIM!", "AHRI İLE KAOSUN ORTASINDAYIM!", '"Baron\'u aldık" dedi!']:
        assert not any("apostrophe" in e for e in Q.problems(t, lang="tr", allowed=al, reliable=None)), t


def test_the_accent_repair_never_changes_a_real_word():
    from sharkyclips.titles import lexicon

    assert lexicon.polish("NASIL ÖLDÜĞÜMÜ ANLAMADIM!", "tr")[0] == "Nasıl öldüğümü anlamadım!"

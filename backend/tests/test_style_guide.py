"""1.2.123 (phase 13.2): "My style" = the creator's own written style guide.

The guide here is MADE UP (a fictional channel, fictional friends, example.com links): the real one is the creator's
private data and never enters the repo. Checks: the file is read as data into rules (socials, people, labels,
hashtag cores, CTA, numbers, examples), saving backs up the style folder, the format is applied by code (capitals,
emojis, game label on the 1st + 4th long title, 55-85 characters, hook in the first 40, hashtags 10-11, tags 12-14),
facts only (a penta / a result / a rank / a friend's name needs a source, the creator's note vs the match data asks
instead of guessing), no copy of an example, no hollow title, and with the guide off everything is as before.
"""

from __future__ import annotations

import contextlib
import json
import re

import pytest

from sharkyclips import analyze
from sharkyclips.project import read_json, write_json_atomic
from sharkyclips.titles import guide, guidewrite, options, style
from test_game_metadata import LOL_TALK, FakeLLM, _project as _meta_project

GUIDE = """# Deniz Oyun yazım notlarım

## 1. Ben kimim
* **Kanal Sahibi:** Deniz Oyun (Deniz)
* **Ana Oyunlar:** League of Legends + Delta Force
* **Ekip / Arkadaşlar:** Kaan (Duo / Jungle), Selin (Support).

## 2. Her açıklamanın altına

```text
🎮 Yayınlar:
🟣 Twitch: https://example.com/denizoyun
📸 Instagram: https://example.com/ig/denizoyun
```

## 3. Uzun videolar (YouTube)

### A. Başlıklar: her videoya 4 farklı varyasyon
1. Hepsi BÜYÜK HARF.
3. Konuya uyan **2 adet emoji** koyarım.
4. 1. ve 4. başlığın sonunda oyun etiketi olur: `(LOL OYNANIŞ)`, `(LEAGUE OF LEGENDS TR)` veya `(DELTA FORCE)`.
5. En iyisi **55-85 karakter** arası.

### B. Açıklama
2. Son cümle hep **"İyi seyirler!"** olur.
3. * *Şablon:* `Beğenip abone olursanız sevinirim, [videoya özel soru] yorumlara yazın! 🎯💬`

### C. Hashtagler (10-11 adet)
* **LoL için sabit çekirdek:** `#LeagueOfLegends #LoLTR #DenizOyun #GamingTR`
* **FPS için sabit çekirdek:** `#DeltaForce #DeltaForceTR` + `#FPSGaming #DenizOyun`

### D. Etiketler (Tags)
* Etiket kutusuna 12-14 adet aranan kelime.
* *Örnek yapı:* `LoL Türkçe Oynanış, LoL [Şampiyon] [Rol], Deniz Oyun LoL, LoL eğlenceli maçlar`

## 4. Shorts

### A. Shorts başlıkları (4 varyasyon)
* Kısa, BÜYÜK HARF, 1-2 emoji, en sonda **`#shorts`**.
* *Örnekler:*
  * `ANNIE İLE KULEYİ TEK BAŞIMA SAVUNDUM! 🔥🐻 #shorts`

### B. Shorts açıklaması
* Bir soru, sonra (`Cevabını yaz 👇🎯`).
* Shorts Hashtagleri (`#LeagueOfLegends #LoLTR #LoLShorts #DenizOyun #Shorts` + şampiyon adı).

### C. Videonun üstündeki yazılar
* **Kanca (ilk 2 saniye):** 3-5 kelime, BÜYÜK HARF + 1 emoji.
  * *Örnekler:* `KULE BENİM 🐻`, `JUNGLE YİNE GELMEDİ 😤`
* **Son 2 saniye soru (CTA):** kısa.
  * *Örnekler:* `Sence bu kuleyi bırakmalı mıydım?`, `Jungle burada gelmeli miydi?`

## 5. Örnekler

### Örnek 1: Annie Mid Savunma
* **Başlıklar:**
  1. `ANNIE İLE KULEYİ TEK BAŞIMA SAVUNDUM! AYI HERKESİ DURDURDU! 🔥🐻 (LOL OYNANIŞ)`
  2. `TİBBERS GELDİ RAKİP KAÇTI! ORTA KORİDORDA KAOS VE KAHKAHA! 😱🔥`
* **Açıklama:**
  > Orta koridorda **Annie** ile kuleyi tek başıma savunduğum bir maç! 🔥🐻
  >
  > Tibbers sahneye çıktığı an rakip beşli dağıldı ve kule ayakta kaldı. İyi seyirler!
* **Hashtagler:** `#LeagueOfLegends #LoLTR #Annie #MidLane #DenizOyun #GamingTR`

### Örnek 2: YouTube Shorts (Annie)
* **Başlık:** `ANNIE İLE KULEYİ TEK BAŞIMA SAVUNDUM! 🔥🐻 #shorts`
* **Ekran İçi Kanca (İlk 2 sn):** `KULE BENİM 🐻`
* **Ekran İçi CTA (Son 2 sn):** `Sence bu kuleyi bırakmalı mıydım?`
"""


@pytest.fixture(autouse=True)
def _no_guide():
    """Every test starts and ends without a saved guide (the throwaway settings folder is shared)."""
    from safe_delete import safe_unlink

    def clear():
        if guide.path().is_file():
            safe_unlink(guide.path())

    clear()
    yield
    clear()


@pytest.fixture
def g():
    return guide.parse(GUIDE.encode("utf-8"), "rehber.md")


@pytest.fixture
def saved(g):
    return guide.save(g, enabled=True)


# ===================================================================== reading the file


def test_the_file_becomes_rules(g):
    assert g["lang"] == "tr" and g["channel_name"] == "Deniz Oyun" and g["channel_tag"] == "#DenizOyun"
    assert g["socials"].splitlines() == ["🎮 Yayınlar:", "🟣 Twitch: https://example.com/denizoyun",
                                         "📸 Instagram: https://example.com/ig/denizoyun"]
    assert g["people"] == ["Kaan", "Selin"]
    assert g["labels"]["lol"] == ["(LOL OYNANIŞ)", "(LEAGUE OF LEGENDS TR)"] and g["labels"]["delta_force"] == ["(DELTA FORCE)"]
    assert g["hashtag_cores"]["lol"][:2] == ["#LeagueOfLegends", "#LoLTR"] and "#DenizOyun" in g["hashtag_cores"]["lol"]
    assert g["hashtag_cores"]["delta_force"][:2] == ["#DeltaForce", "#DeltaForceTR"]
    assert g["shorts_cores"]["lol"] == ["#LeagueOfLegends", "#LoLTR", "#LoLShorts", "#DenizOyun", "#Shorts"]
    assert g["fixed_tags"] == ["LoL Türkçe Oynanış", "Deniz Oyun LoL", "LoL eğlenceli maçlar"]
    assert g["cta_long"] == "Beğenip abone olursanız sevinirim, {question} yorumlara yazın! 🎯💬"
    assert g["sign_off"] == "İyi seyirler!" and g["shorts_comment"] == "Cevabını yaz 👇🎯"
    assert g["rules"]["long_titles"] == 4 and g["rules"]["long_emojis"] == 2 and g["rules"]["long_len"] == [55, 85]
    assert g["rules"]["hashtags"] == [10, 11] and g["rules"]["tags"] == [12, 14] and g["rules"]["hook_words"] == [3, 5]
    assert g["rules"]["short_emojis"] == [1, 2]
    assert [e["format"] for e in g["examples"]] == ["long", "short"] and g["examples"][0]["game"] == "lol"
    assert g["hooks"] == ["KULE BENİM 🐻", "JUNGLE YİNE GELMEDİ 😤"]
    assert g["ctas"] == ["Sence bu kuleyi bırakmalı mıydım?", "Jungle burada gelmeli miydi?"]
    s = guide.summary(g)
    assert s["people"] == ["Kaan", "Selin"] and s["examples"]["long"] == 1 and not s["missing"]


def test_the_file_is_only_data():
    with pytest.raises(ValueError):
        guide.parse(b"\x00\x01binary" * 10)
    with pytest.raises(ValueError):
        guide.parse(b"x" * (guide.MAX_BYTES + 1))
    weird = GUIDE.replace("https://example.com/denizoyun", "javascript:alert(1) https://example.com/denizoyun")
    g = guide.parse(weird)
    assert "javascript" not in "".join(ln for ln in g["socials"].splitlines() if "http" in ln.split(":", 1)[0])
    assert "\u202e" not in guide.parse(GUIDE + "\n\u202eabc")["socials"]


def test_save_backs_up_and_the_switch_only_applies_to_its_language(g):
    style.save({"examples": [{"title": "ESKİ BAŞLIK!", "format": "short"}]})  # an older My style file exists
    out = guide.save(g, enabled=False)
    backups = [p for p in guide.folder().iterdir() if p.is_dir() and p.name.startswith("backup-")]
    assert backups and (backups[0] / "profile.json").is_file()
    assert not out["enabled"] and guide.on("tr") is None
    guide.set_enabled(True)
    assert guide.on("tr") is not None and guide.on("en") is None and guide.on(None) is None


# ===================================================================== off = exactly as before


def test_off_changes_nothing(g):
    before_active, before_digest, before_layout = style.active("tr"), style.digest("tr", "lol", "short"), style.layout("tr")
    guide.save(g, enabled=False)
    assert style.active("tr") == before_active
    assert style.digest("tr", "lol", "short") == before_digest
    assert style.layout("tr") == before_layout
    guide.set_enabled(True)
    a = style.active("tr")
    assert a is not None and a["guide"]["channel_tag"] == "#DenizOyun"
    assert style.layout("tr") == {"label": "", "short_socials": True, "block": g["socials"]}
    assert style.active("en") == before_active if before_active is None else True


# ===================================================================== the form, by code

FACTS = {"events": [{"key": "lol_pentakill", "word": "pentakill", "label": "Pentakill", "hashtags": ["#Pentakill"],
                     "tags": ["LoL pentakill"]}],
         "terms": [{"term": "Ahri", "kind": "champions", "src": "game"}]}


def test_long_titles_get_the_label_on_the_first_and_the_fourth(g):
    cores = [{"core": c, "style": "story"} for c in (
        "Ahri ile beşini de tek başıma indirdim, lazerler durmadı",
        "Ahri ile pentakill geldi, rakip takım ne olduğunu anlamadı",
        "Lazer yağmuru başladı ve Ahri ile beş kişiyi yere serdim",
        "Ahri ile yalnız başıma beş kişiyi sildim, chat kendini kaybetti")]
    out = guidewrite.assemble_titles(cores, g, "long", lang="tr", moment="skill", facts=FACTS, names={"Ahri"}, gid="lol")
    assert len(out) == 4
    for i, t in enumerate(out):
        assert not guidewrite.format_problems(t["text"], g, "long", i, "lol"), (t["text"], guidewrite.format_problems(t["text"], g, "long", i, "lol"))
    assert out[0]["text"].endswith("(LOL OYNANIŞ)") and out[3]["text"].endswith("(LEAGUE OF LEGENDS TR)")
    assert "(" not in out[1]["text"] and "(" not in out[2]["text"]
    assert "AHRI" in out[0]["text"] and "VİKTOR" not in out[0]["text"]  # a name keeps its own I
    assert "İLE" in out[0]["text"] and "BEŞİNİ" in out[0]["text"]  # Turkish capitals


def test_short_title_hook_first_and_never_cut_inside_a_word(g):
    t = guidewrite.finish("Ahri ile pentakill aldım ama maçı yine de kaybettik", g, "short", lang="tr",
                          moment="skill", facts=FACTS, names={"Ahri"})
    assert not guidewrite.format_problems(t, g, "short"), (t, guidewrite.format_problems(t, g, "short"))
    long_core = " ".join(["Ahri ile pentakill aldım"] + ["sonra yine savaştık"] * 8)
    t = guidewrite.fit_short(guidewrite.finish(long_core, g, "short", lang="tr", moment="skill", facts=FACTS,
                                               names={"Ahri"}), g, lang="tr", moment="skill", facts=FACTS,
                             names={"Ahri"})
    assert len(t) <= 100 and re.search(r"[!?] \S+$", t)  # ends in a mark + the emojis, not half a word
    assert guide.youtube_title(t).endswith("#shorts") or len(t) + 8 > 100
    assert "#" not in guide.plain_title(guide.youtube_title("BU BİR TEST! 🔥"))


def test_hook_is_three_to_five_words_and_one_emoji(g):
    h = guidewrite.finish_hook("Ahri ile penta yaptım", lang="tr", moment="skill", facts=FACTS, names={"Ahri"}, g=g)
    assert not guidewrite.hook_problems(h, g) and h.startswith("AHRI İLE PENTA YAPTIM")
    assert guidewrite.finish_hook("çok uzun bir kanca metni burada yazıyor", lang="tr", moment=None, facts={},
                                  names=set(), g=g) == ""
    assert guidewrite.shorten_hook("Ahri ile beşini de tek başıma indirdim, lazerler durmadı", g, lang="tr",
                                   moment="skill", facts=FACTS, names={"Ahri"}) == ""  # never a cut clause
    short = guidewrite.shorten_hook("Beşini de indirdim, Ahri ile kimse kaçamadı!", g, lang="tr",
                                    moment="skill", facts=FACTS, names={"Ahri"})
    assert short.startswith("BEŞİNİ DE İNDİRDİM") and not guidewrite.hook_problems(short, g)


# ===================================================================== facts before style


def test_claims_need_a_source(g):
    src = guidewrite.sources(facts={"events": [{"key": "lol_triplekill"}]}, clip_text="kule altında üç kişiyi aldım",
                             project_title="ranked gece", people=g["people"])
    assert guidewrite.unsupported("AHRI İLE PENTA YAPTIM", src)  # a triple is never a penta
    assert not guidewrite.unsupported("ÜÇTE ÜÇ TRIPLE KILL ALDIM", src)
    assert guidewrite.unsupported("MAÇI KAZANDIK", src) and guidewrite.unsupported("MAÇI KAYBETTİK", src)
    assert guidewrite.unsupported("BRONZ SUPPORT İLE OYNADIM", src)
    assert guidewrite.unsupported("KAAN YİNE GELMEDİ", src)  # a friend's name nobody said
    assert guidewrite.unsupported("1v9 TAŞIDIM", src) and guidewrite.unsupported("3'LÜ PRE KEYFİ", src)
    ok = guidewrite.sources(facts={"events": [{"key": "lol_defeat"}]}, clip_text="kaan jungle gel dedim",
                            people=g["people"])
    assert not guidewrite.unsupported("KAAN YİNE GELMEDİ, MAÇI KAYBETTİK", ok)


def test_the_note_wins_but_a_contradiction_asks():
    note = guidewrite.sources(facts={"events": []}, story="Ahri ile penta yaptım ama kaybettik", whole_match=True)
    assert not guidewrite.unsupported("AHRI İLE PENTA YAPTIM AMA KAYBETTİK", note)  # the long video: the whole match
    one = guidewrite.sources(facts={"events": []}, story="Ahri ile penta yaptım ama kaybettik")
    assert guidewrite.unsupported("AHRI İLE PENTA YAPTIM AMA KAYBETTİK", one)  # one clip: its own data / words only
    clash = guidewrite.sources(facts={"events": [{"key": "lol_triplekill"}, {"key": "lol_victory"}]},
                               story="Ahri ile penta yaptım ama kaybettik")
    assert {c["kind"] for c in clash["conflicts"]} == {"multikill", "result"}
    assert clash["conflicts"][0] == {"kind": "multikill", "story": "penta", "data": "triple"}
    assert guidewrite.unsupported("PENTA YAPTIM", clash) and guidewrite.unsupported("TRIPLE ATTIM", clash)
    assert guidewrite.unsupported("MAÇI KAZANDIK", clash)  # neither side is written


def test_no_copies_no_hollow_titles_no_banned_words(g):
    assert guidewrite.copies("Annie ile kuleyi tek başıma savundum bugün", g)
    assert not guidewrite.copies("Ahri ile beşini de tek başıma indirdim", g)
    anc = guidewrite.anchors(facts=FACTS, names=["Ahri"])
    assert guidewrite.hollow("EFSANE MAÇ OLDU!", anc) and not guidewrite.hollow("AHRI İLE EFSANE MAÇ!", anc)
    assert guidewrite.banned("BU NE TERÖR!") and not guidewrite.banned("BU NE MAÇ!")
    assert guidewrite.proof_tr("arkanaya yaslan")[0] == "arkana yaslan"


# ===================================================================== hashtags + tags


def test_hashtags_most_important_first_and_ten_to_eleven(g):
    h = guidewrite.hashtags(g, fmt="long", gid="lol", game_name="League of Legends", facts=FACTS, champion=None,
                            moment="skill")
    assert h[:3] == ["#Ahri", "#LeagueOfLegends", "#Pentakill"] and 10 <= len(h) <= 11, h
    assert len({x.casefold() for x in h}) == len(h) and "#Shorts" not in h
    s = guidewrite.hashtags(g, fmt="short", gid="lol", game_name="League of Legends", facts=FACTS, champion=None,
                            moment="skill")
    assert 10 <= len(s) <= 11 and "#Shorts" in s and s[:3] == h[:3]
    t = guidewrite.tags(g, gid="lol", game_name="League of Legends", facts=FACTS, champion=None,
                        bank_tags=["LoL Türkçe", "League of Legends"])
    from sharkyclips.web.multipost import tags_length

    assert 12 <= len(t) <= 14 and tags_length(t) <= 500 and t[0] == "LoL Türkçe Oynanış", t
    assert "LoL Ahri" in t and "Deniz Oyun LoL" in t


# ===================================================================== the whole thing with a (fake) AI


class GuideLLM(FakeLLM):
    def json(self, system, prompt, schema, check=None, soft=None, **kw):
        props = schema["properties"]
        self.prompts.append(prompt)
        if "hook" in props and "titles" in props:
            return {"hook": "Ahri ile penta yaptım", "titles": [
                {"kind": "story", "text": "Ahri ile pentakill aldım, rakip beşli ne olduğunu anlamadı"},
                {"kind": "fact", "text": "Ahri ile beşini de tek başıma indirdim"},
                {"kind": "reaction", "text": "Lazerler durmadı, Ahri ile beş kişiyi sildim"},
                {"kind": "contrast", "text": "Herkes kaçtı ama Ahri ile pentakill geldi"},
                {"kind": "story", "text": "Annie ile kuleyi tek başıma savundum"},  # copies the example
                {"kind": "fact", "text": "Kaan ile 3'lü pre maçı kazandık"}]}  # made up
        if "intro" in props:
            return {"intro": "Ahri ile kule altında pentakill aldığım bir maç!",
                    "story": ["Lazerleri art arda attım ve rakipler dağıldı.", "Takım arkadaşlarım geride kaldı.",
                              "Sonunda beşini de tek başıma indirdim."],
                    "comment_topic": "sizin en çok sevdiğiniz Ahri anınızı"}
        if "summary" in props:
            return {"summary": "Ahri ile kule altında beşini de tek başıma indirdim.",
                    "question": "Siz bu savaşa girer miydiniz?"}
        return super().json(system, prompt, schema, check=check, soft=soft, **kw)


def _lol_project(pid: str):
    p = _meta_project(pid, "viktor ranked", LOL_TALK.replace("Yasuo", "Ahri"))
    cand = {"id": "c01", "rank": 1, "start": 10.0, "end": 30.0, "duration": 20.0, "hype_score": 80, "hype_raw": 0.4,
            "signal_scores": {}, "text": LOL_TALK, "reasons": [{"t": 15, "code": "lol_pentakill", "value": "Ahri"}]}
    write_json_atomic(p.dir / "highlights.json", {"mode": "gaming", "duration": 120, "candidates": [cand]})
    return p


def _fake(monkeypatch, fake):
    from sharkyclips import llm

    @contextlib.contextmanager
    def lazy(model=None):
        yield fake

    monkeypatch.setattr(llm, "lazy_session", lazy)
    monkeypatch.setattr(llm, "session", lazy)


def _texts(p):
    c = read_json(p.dir / "highlights.json")["candidates"][0]
    pub = c["publish"]
    return {k: pub.get(k) for k in ("titles", "title_options", "hashtags", "tags", "description", "hook_text")}


def test_analysis_in_the_guide(monkeypatch, saved):
    _fake(monkeypatch, GuideLLM())
    p = _lol_project("guide-an")
    analyze.analyze_project(p, out_lang="tr", translate=False)
    t = _texts(p)
    opts = [o["text"] for o in t["title_options"]]
    assert len(opts) == 4 and len(set(opts)) == 4, opts
    for o in opts:
        assert not guidewrite.format_problems(o, saved, "short"), (o, guidewrite.format_problems(o, saved, "short"))
        assert "ANNIE" not in o and "KAAN" not in o and "KAZANDIK" not in o
    assert not guidewrite.hook_problems(t["hook_text"], saved), t["hook_text"]
    body = t["description"]
    assert "**" not in body and "Cevabını yaz 👇🎯" in body and "?" in body
    assert 10 <= len(t["hashtags"]) <= 11 and t["hashtags"][1] == "#LeagueOfLegends"
    assert 12 <= len(t["tags"]) <= 14
    # sharing: "#shorts" only at the end of the YouTube title; the guide's hashtags + social block in the description
    from sharkyclips.project import get_project
    from sharkyclips.web import multipost

    proj = get_project("guide-an")
    cand = read_json(p.dir / "highlights.json")["candidates"][0]
    d = multipost.drafts(proj, cand)
    assert d["youtube"]["title"].endswith(" #shorts") and d["youtube"]["title"].count("#") == 1
    full = d["youtube"]["full_description"]
    assert "https://example.com/denizoyun" in full and full.count("#") >= 10 and "Hashtag" not in full
    assert "#shorts" not in d["tiktok"]["caption"].lower() and len(re.findall(r"#\w+", d["tiktok"]["caption"])) <= 5
    for p in ("tiktok", "reels"):  # the guide's links reach Instagram / TikTok whole, line by line
        assert "Twitch: https://example.com/denizoyun" in d[p]["caption"], d[p]["caption"]


def test_off_is_exactly_as_before(monkeypatch, g):
    from sharkyclips import channelstyle

    monkeypatch.setattr(channelstyle, "remember", lambda *a, **k: None)  # the app's "recent titles" between the runs
    _fake(monkeypatch, GuideLLM())
    p = _lol_project("guide-off-a")
    analyze.analyze_project(p, out_lang="tr", translate=False)
    before = _texts(p)
    guide.save(g, enabled=False)
    q = _lol_project("guide-off-b")
    analyze.analyze_project(q, out_lang="tr", translate=False)
    assert _texts(q) == before
    assert len(before["title_options"]) == 3  # the 1.2.122 options


def test_long_video_in_the_guide(monkeypatch, saved):
    from sharkyclips import longmeta

    _fake(monkeypatch, GuideLLM())
    p = _lol_project("guide-long")
    analyze.analyze_project(p, out_lang="tr", translate=False)
    out = longmeta.write(p, kind="full", lang="tr", force=True)
    assert out["profile"] == "guide" and len(out["titles"]) == 4, out["titles"]
    for i, t in enumerate(out["titles"]):
        assert not guidewrite.format_problems(t, saved, "long", i, "lol"), (t, guidewrite.format_problems(t, saved, "long", i, "lol"))
    body = out["body"]
    paras = body.split("\n\n")
    assert len(paras) == 3 and paras[1].endswith("İyi seyirler!") and paras[2].startswith("Beğenip abone")
    assert "sizin en çok sevdiğiniz Ahri anınızı yorumlara yazın" in paras[2]
    assert 10 <= len(out["hashtags"]) <= 11 and 12 <= len(out["tags"]) <= 14


def test_api_preview_save_switch_and_story(saved):
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    with TestClient(app) as c:
        r = c.post("/api/mystyle/guide/preview", json={"text": GUIDE, "name": "rehber.md"}).json()
        assert r["summary"]["channel_tag"] == "#DenizOyun"
        assert c.post("/api/mystyle/guide/preview", json={"text": GUIDE, "name": "x.exe"}).status_code >= 400
        v = c.put("/api/mystyle/guide", json={"enabled": False}).json()
        assert v["exists"] and not v["enabled"] and guide.on("tr") is None
        v = c.post("/api/mystyle/guide", json={"text": GUIDE, "name": "rehber.md"}).json()
        assert v["enabled"] and guide.on("tr") is not None
        p = _lol_project("guide-story")
        r = c.put(f"/api/projects/{p.id}/story", json={"text": "  Ahri ile   penta yaptım  "}).json()
        assert r["text"] == "Ahri ile penta yaptım"
        assert read_json(p.dir / "meta.json")["story"] == "Ahri ile penta yaptım"
        r = c.put(f"/api/projects/{p.id}/story", json={"text": "Ahri\u202e ile\u200b penta"}).json()
        assert r["text"] == "Ahri ile penta"  # bidi / zero-width signs never reach a prompt or a title
        assert c.put(f"/api/projects/{p.id[:-2]}/story", json={"text": "x"}).status_code == 404  # exact id only
        assert c.put(f"/api/projects/{p.id}/story", json={"text": ""}).json()["text"] == ""


def test_story_reaches_the_prompt_and_its_contradiction_is_kept(monkeypatch, saved):
    fake = GuideLLM()
    _fake(monkeypatch, fake)
    p = _lol_project("guide-note")
    meta = p.load_meta()
    meta["story"] = "Ahri ile quadra attım ama kaybettik"  # the match data says pentakill
    p.save_meta(meta)
    analyze.analyze_project(p, out_lang="tr", translate=False)
    assert not any("quadra attım" in x for x in fake.prompts)  # a note the match data contradicts is never used
    pub = read_json(p.dir / "highlights.json")["candidates"][0]["publish"]
    assert pub["title_checks"]["conflicts"][0]["kind"] == "multikill"
    for o in pub["title_options"]:
        assert not re.search(r"PENTA|QUADRA|BEŞ|DÖRT", o["text"]), o["text"]


def test_nothing_private_in_the_repo():
    """The repo carries only made-up guides (this file); no real channel's links or names in the guide code."""
    from pathlib import Path

    src = (Path(guide.__file__).read_text(encoding="utf-8") + Path(guidewrite.__file__).read_text(encoding="utf-8"))
    assert not re.search(r"https?://(?!example\.com)[\w.]+\.(?:com|tv)/\w+", src)
    assert json.dumps(guide.DEFAULTS)
    assert options.N_OPTIONS == 3


def test_the_cover_never_shows_the_game_label_or_the_shorts_tag(saved):
    from sharkyclips import cover

    assert cover.words_of("KAAN İLE BARONU ÇALDIK 😱🔥 (LEAGUE OF LEGENDS TR)", 60) == "KAAN İLE BARONU ÇALDIK"
    assert cover.words_of("BARON (LEAGUE OF LEGENDS)", 60) == "BARON (LEAGUE OF LEGENDS)"  # not the guide's label
    assert cover.words_of("BARONU ÇALDIK! ŞAKA DEĞİL 😱 #shorts", 60) == "BARONU ÇALDIK! ŞAKA DEĞİL"
    assert cover.words_of("Yeni rekor (ikinci deneme)", 60) == "Yeni rekor (ikinci deneme)"  # not a game: kept


def test_guide_end_question_may_say_sence_but_only_about_this_clip():
    from sharkyclips import question

    assert question.problem("Sence Ahri o dalgayı nasıl temizledi?", "tr", set()) is not None  # off: stock as before
    assert question.problem("Sence Ahri o dalgayı nasıl temizledi?", "tr", set(), guided=True) is None
    anc = guidewrite.anchors(facts={"events": [{"label": "baron", "word": "baron"}]}, names=["Ahri"], what="baron çaldık")
    assert not guidewrite.hollow("Sence o baron hırsızlığı hak edildi mi?", anc)
    assert guidewrite.hollow("Sence bu oyunu kim taşıdı?", anc)


def test_the_title_link_from_the_guide_to_youtube_only():
    assert guide.youtube_title("BARONU ÇALDIK! ŞAKA DEĞİL 😱") == "BARONU ÇALDIK! ŞAKA DEĞİL 😱 #shorts"
    assert guide.plain_title("**BARONU ÇALDIK!** 😱 #shorts") == "BARONU ÇALDIK! 😱"
    long = "A" * 95
    assert guide.youtube_title(long) == long  # no room: the tag is left out, nothing is cut


def test_options_that_open_alike_count_as_one_and_names_keep_their_spelling():
    assert guidewrite.same_start("MEZUN OLDUK DERKEN DOUBLE KILL YAPTI! ⚔️🔥", "MEZUN OLDUK DERKEN DOUBLE KILL PATLADI! 😎🔥")
    assert not guidewrite.same_start("AHRI İLE BARONU ÇALDIK! 🔥", "BARONU AHRI İLE ÇALDIK! 🔥")
    assert guidewrite.restore_names("Sakin plan... Ama lıssandra ejderi yaktı!", {"Lissandra"}) == \
        "Sakin plan... Ama Lissandra ejderi yaktı!"
    assert guidewrite._sent("Siz deLeague of Legends'te böyle anlar yaşadınız mı?").startswith("Siz de League")
    assert guidewrite.question_score_text("Sence o baronu kim çaldı?") == "o baronu kim çaldı?"


def test_event_titles_name_the_champion_when_one_is_known(g):
    src = guidewrite.sources(facts={"events": [], "terms": []}, clip_text="öldüm", project_title="ahri mid")
    cores = guidewrite.safe_cores(g, "short", facts={"events": [], "terms": []}, moment="death", lang="tr",
                                  what="I died", champion="Ahri", used=[], src=src, anc=set(), gid="lol")
    named = [c for c in cores if "Ahri" in c or "AHRI" in c]
    assert named and cores.index(named[0]) == 0


def test_description_editor_drops_broken_sentences():
    class Editor:
        def __init__(self, scores):
            self.scores = scores

    from sharkyclips.titles import quality

    def fake_score(model, texts, lang):
        return [model.scores.get(t, 0.3) for t in texts]

    import pytest as _pt

    mp = _pt.MonkeyPatch()
    mp.setattr(quality, "score", fake_score)
    try:
        d = {"intro": "Ahri ile baronu çaldık.", "story": ["İyi cümle bir.", "Çift ölü yaptım.", "İyi cümle iki."]}
        assert guidewrite.editor_problems(Editor({"Çift ölü yaptım.": 0.1}), d, "long", "tr") == []
        assert d["story"] == ["İyi cümle bir.", "İyi cümle iki."]
        short = {"summary": "Nautilus ile menzil yaptım.", "question": "Sence o baronu kim çaldı?"}
        errs = guidewrite.editor_problems(Editor({"Nautilus ile menzil yaptım.": 0.11}), short, "short", "tr")
        assert errs and errs[0].startswith("summary") and len(errs) == 1
    finally:
        mp.undo()


def test_english_game_words_survive_turkish_lowercase_and_a_wrong_question_form_is_caught():
    assert guidewrite.ascii_back("Ahri ile pentakıll attım, sıktı!") == "Ahri ile pentakill attım, sıktı!"
    src = guidewrite.sources(facts={"events": [{"label": "penta", "word": "penta"}]}, clip_text="penta yaptım")
    assert guidewrite.question_problem("Penta atıp kaybetmek gibi bir durum yaşadı mıdınız?", "tr", src) == \
        "wrong grammar"
    assert guidewrite.question_problem("O pentayı hak ettim mi?", "tr", src) is None


def test_a_hostile_file_is_read_fast():
    """Long runs that make nested patterns backtrack (found in the 1.2.123 security review) stay quick."""
    import time

    bad = GUIDE + "\n(" + "A" * 4000 + "x\n## " + " " * 30000 + "\n" + "*" * 20000 + "\n"
    t = time.perf_counter()
    guide.parse(bad[: guide.MAX_BYTES], "kotu.md")
    assert time.perf_counter() - t < 2.0


def test_without_a_guide_share_texts_covers_and_questions_stay_as_before():
    """1.2.123 review: nothing outside the guide changes (covers, markdown in typed texts, question marks)."""
    from sharkyclips import cover, platforms, publishing, question

    assert guide.on(None) is None and guide.on("tr") is None
    assert cover.words_of("I missed every shot (lol)", 60) == "I missed every shot (lol)"
    assert "**big**" in publishing.compose_description("a **big** play", [], None, lang="en", short=True)
    assert question.clean("Hangisini seçerdin...?", "tr") == "Hangisini seçerdin...?"
    assert "**" in platforms.caption("tiktok", "my **typed** title", "", [], None, lang="en")
    assert style.proofread_tr("arkanaya yaslan")[0] == "arkanaya yaslan"  # the guide's typo list is its own
    assert guidewrite.proof_tr("arkanaya yaslan")[0] == "arkana yaslan"


def test_the_note_stays_out_of_the_scores_and_backs_only_the_whole_match():
    meta = {"title": "ahri mid", "story": "Ahri ile penta yaptım ama kaybettik"}
    c = {"duration": 30.0, "rank": 1, "hype_score": 80, "start": 0.0, "end": 30.0, "signals": {}}
    judge = analyze._context_block(meta, "gaming", c, {"segments": []})
    assert "penta" not in judge and "penta" in analyze._context_block(meta, "gaming", c, {"segments": []}, story=True)
    clip = guidewrite.sources(facts={"events": []}, clip_text="öldüm", story=meta["story"])
    full = guidewrite.sources(facts={"events": []}, clip_text="öldüm", story=meta["story"], whole_match=True)
    assert guidewrite.unsupported("AHRI İLE PENTA YAPTIM!", clip) and not guidewrite.unsupported("AHRI İLE PENTA YAPTIM!", full)


def test_only_a_turkish_guide_is_taken():
    en = ("# My channel notes\n\n## Long videos\n### Titles for the video and the description\n"
          "1. All capitals and the title with 2 emojis for the long video, with the game label.\n") * 3
    with pytest.raises(ValueError, match="not_turkish"):
        guide.parse(en, "notes.md")


def test_broken_model_text_is_never_a_description():
    assert guidewrite.broken_text("comment_topic_suggestion_1 geldi.")  # the answer format leaked
    assert guidewrite.broken_text("Tuzağa yak. lanarak düştük.")  # a word split by a dot
    assert not guidewrite.broken_text("Lucian vs. Thresh, 1. dakikada ilk kan geldi.")
    assert not guidewrite.broken_text("Baronu aldık. Sonra maçı kazandık.")


def test_stock_lines_and_cut_off_hooks_never_pass(g):
    anc = guidewrite.anchors(facts={"events": [{"key": "lol_ace", "word": "ace"}]}, names=["Ahri"])
    assert guidewrite.hollow("AHRI İLE MAÇTAN BİR AN! EKİP BAĞIRDI!", anc)  # a stock line, even with the name
    assert guidewrite.hollow("AHRI İLE ŞOV ZAMANI!", anc, names=["Ahri"])  # a name alone is not concrete
    assert not guidewrite.hollow("AHRI İLE ACE ALDIK!", anc, names=["Ahri"])
    assert guidewrite.hook_problems("AHRI ACE AMA ⚔️", g) and guidewrite.hook_problems("AHRI İLE MAÇTAN 😤", g)
    assert not guidewrite.hook_problems("AHRI İLE ACE ALDIK ⚔️", g)
    q = guidewrite.quote_cores(["kaç tane geliyor ya", "a", "comment_x geldi"], "tr")
    assert q == ['"kaç tane geliyor ya!"']  # what was really said, when no event is known
    assert guidewrite.shorten_hook(q[0], g, lang="tr", moment=None, facts={}, names=set()).startswith("KAÇ TANE")


def test_hooks_are_whole_clauses_and_options_never_repeat_a_clause(g):
    h = guidewrite.shorten_hook("AHRI İLE SAVAŞ BİR ANDA BAŞLADI! BUNU HİÇ BEKLEMEDİM!", g, lang="tr", moment=None,
                                facts={}, names={"Ahri"})
    assert h.startswith("BUNU HİÇ BEKLEMEDİM")  # the first clause has 7 words: never cut, the next whole one
    assert guidewrite.same_clause("AHRI İLE İLK KANI ALDIM! İKİSİNİ BİRDEN İNDİRDİM! 💥",
                                  "AHRI İLE İKİSİNİ BİRDEN İNDİRDİM! TEMİZ OLDU! 🔥")
    assert guidewrite.WRONG_MI_TR.search("Bu vuruşu hak etmişti mi?")
    assert guidewrite.proof_tr("Ahri ile şut down aldım")[0] == "Ahri ile shutdown aldım"


def test_the_long_fallback_tells_only_the_match_data():
    fb = guidewrite.FALLBACK["tr"]
    story = guidewrite.fact_story({"events": [{"key": "lol_victory"}, {"key": "lol_triplekill"}]}, "Ahri", "tr", fb)
    assert story[0] == "Bu maçta Ahri oynadım." and "Triple kill aldım." in story and "Maçı kazandık." in story
    assert story[-1] == fb["story"] and len(story) <= 4
    assert guidewrite.fact_topic("Ahri", "tr", fb) == "bu maçtaki en sevdiğiniz Ahri anını"


def test_open_quote_marks_and_repeated_short_clauses():
    assert guidewrite.broken_text("Allah' demek bağırmaktan mı daha iyi?")
    assert not guidewrite.broken_text("'Allah' diye bağırdım, Ace'i aldık.")
    assert guidewrite.same_clause("ZAFER BİZİM! 🏆", "ZAFER BİZİM! BU SEFER TUTTU! 💪")
    assert guidewrite.quote_cores(["koyma gülüm", "youtube 'a gider çıtır"], "tr") == []  # too short / broken


def test_review_false_positives_stay_fine(g):
    assert not guidewrite.broken_text("Ahri vb. şampiyonlar geldi, Baron vs. hepsini aldık.")
    assert not guidewrite.broken_text("Onun dediği ‘bitti’ oldu, takım “Baron”'u bıraktı.")
    assert not guidewrite.WRONG_MI_TR.search("Sence bu ulti kötü müdür?")
    assert guidewrite.proof_tr("arkanaya yaslandım")[0] == "arkama yaslandım"
    assert not guidewrite.hook_problems("BU SEFER GERÇEKTEN ⚔️", g) and not guidewrite.filler("MAÇTAN BİR ANDA ÇIKTIM")
    assert not guidewrite.same_clause("İLK KANI ALDIM! BU NE YA!", "ZED ÇOK SERT GELDİ! BU NE YA?!")
    fb = guidewrite.FALLBACK["tr"]
    assert guidewrite.fact_story({"events": []}, None, "tr", fb) == [fb["story"]]  # a guessed champion is never told


def test_long_video_takes_the_champion_of_its_one_match_only_in_guide_mode(tmp_path):
    from sharkyclips import longmeta
    from sharkyclips.project import write_json_atomic

    class P:
        dir = tmp_path
    one = {"used": True, "confidence": "high", "matches": [{"champion": "Ahri", "inside": False}], "champion": "Ahri"}
    write_json_atomic(tmp_path / "game_events.json", one)
    assert longmeta._events_champion(P()) == "Ahri"
    two = {**one, "matches": [{"champion": "Ahri"}, {"champion": "Zed"}]}
    write_json_atomic(tmp_path / "game_events.json", two)
    assert longmeta._events_champion(P()) is None  # two matches: never the first one's champion
    write_json_atomic(tmp_path / "game_events.json", [1, 2])
    assert longmeta._events_champion(P()) is None
    assert "_events_champion" not in __import__("inspect").getsource(longmeta._basis)  # guide off: unchanged


def test_stock_line_with_an_ending_and_short_twins():
    assert guidewrite.filler("AHRI İLE KAOSUN ORTASINDAYIM! BEN BİLE ŞAŞIRDIM!")
    assert not guidewrite.filler("MAÇTAN BİR ANDA ÇIKTIM")
    assert guidewrite.same_start("TAKIM SAVAŞINA DALDIK! 😱", "TAKIM SAVAŞINA GİRDİK! 🔥")
    assert not guidewrite.same_start("ACE ATTIK! EKİP BAĞIRDI!", "ACE! RAKİP TAKIMI TEMİZLEDİK!")
    assert not guidewrite.same_start("AHRI İLE PENTAKILL ATTIM!", "AHRI İLE SHUTDOWN ALDIM!")

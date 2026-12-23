"""1.2.99: every text ClipShift writes for a video is in THAT video's language, in all 12 languages.

The bug: a Turkish UI got English titles. config.json always carries the default output_language "en" (every
save writes the defaults), which hid the UI language; the language picked at the top of the create screen
never reached the project; safe titles existed only in Turkish / English; English answers of the AI passed
for every Latin-script language; "Write again" / manual clips / "Score it" reused the old analysis' language.
"""

import json

import pytest

from sharkyclips import analyze, config, languages
from sharkyclips.project import Project, write_json_atomic
from sharkyclips.titles import banks, locales, options, quality

ALL = languages.codes()
NOT_EN = [c for c in ALL if c != "en"]
KEYS = ("output_language", "content_language", "ui_language")
ENGLISH = ["I DIED OUT OF NOWHERE!", "WE COULD NOT STOP LAUGHING!", "YOU HAVE TO SEE THIS!",
           "HOW DID I DIE THERE?!", "THE FIGHT EXPLODED!", "WATCH UNTIL THE END!"]
EVENTS = [{"key": "lol_pentakill", "label": "Pentakill"}, {"key": "lol_baron_steal", "label": "Baron steal"}]


@pytest.fixture(autouse=True)
def _restore_config():
    before = config.load()
    yield
    cfg = config.load()
    for k in KEYS:
        if k in before:
            cfg[k] = before[k]
        else:
            cfg.pop(k, None)
    config.save(cfg)


def _project(pid: str, meta: dict | None = None) -> Project:
    d = config.workspace_dir() / pid
    d.mkdir(parents=True, exist_ok=True)
    write_json_atomic(d / "meta.json", {"id": pid, "title": "viktor penta", "mode": "gaming", **(meta or {})})
    return Project(id=pid, dir=d)


# ------------------------------------------------------------------ which language

def test_ui_language_is_used_when_no_content_language_was_chosen():
    """THE bug: Turkish UI + the default output_language "en" in config.json -> English titles."""
    cfg = config.load()
    cfg.pop("content_language", None)
    cfg["output_language"] = config.DEFAULTS["output_language"]  # what every saved config.json carries
    cfg["ui_language"] = "tr"
    config.save(cfg)
    assert languages.content_language() == "tr"


def test_order_explicit_project_setting_ui():
    config.update(ui_language="de")
    cfg = config.load()
    cfg.pop("content_language", None)
    config.save(cfg)
    p = _project("lang-order")
    assert languages.content_language(None, p) == "de"  # nothing chosen: the UI language
    config.update(content_language="fr", output_language="fr")
    assert languages.content_language(None, p) == "fr"  # the Settings choice
    meta = p.load_meta()
    meta["content_language"] = "ja"  # picked at the top when this video was made
    p.save_meta(meta)
    assert languages.content_language(None, p) == "ja"  # the video's own choice wins
    assert languages.content_language("pl", p) == "pl"  # this run's explicit choice wins over all


def test_old_output_language_choice_still_counts():
    cfg = config.load()
    cfg.pop("content_language", None)
    cfg.update(output_language="es", ui_language="tr")  # chosen in a version before 1.2.53
    config.save(cfg)
    assert languages.content_language() == "es"


def test_language_picked_at_the_top_is_stored_on_the_project():
    from sharkyclips.web import app as A

    p = _project("lang-top")
    A.set_project_language(p, "tr")
    assert p.load_meta()["content_language"] == "tr"
    A.set_project_language(p, "es")  # a choice made later on the project is never overwritten
    assert p.load_meta()["content_language"] == "tr"
    q = _project("lang-top-bad")
    A.set_project_language(q, "klingon")
    A.set_project_language(q, None)
    assert "content_language" not in q.load_meta()


def test_create_endpoints_pass_the_top_language(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from sharkyclips.web import app as A

    seen = {}

    class J:
        def to_dict(self):
            return {"id": "j1"}

    def fake_import(source, mode, language, title, cleanup=None, extra=None):
        seen.update(extra or {})
        return J()

    monkeypatch.setattr(A, "submit_import", fake_import)
    client = TestClient(A.app)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0" * 64)
    r = client.post("/api/easy/projects", json={"path": str(video), "mode": "gaming", "language": "auto",
                                                "content_language": "pt"})
    assert r.status_code == 200, r.text
    assert seen["content_language"] == "pt"
    seen.clear()
    r = client.put("/api/uploads?filename=x.mp4&mode=gaming&language=auto&easy=true&content_language=hu",
                   content=b"0" * 64, headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    assert seen["content_language"] == "hu"


def test_rewrite_paths_never_pass_the_old_analysis_language():
    """Write again, manual clip, "Let the AI write", "Score it": the project's language NOW."""
    from pathlib import Path

    web = Path(analyze.__file__).parent / "web"
    for f in web.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert 'lang=(hl.get("analysis") or {}).get("language")' not in text, f.name
        assert 'lang = (hl.get("analysis") or {}).get("language")' not in text, f.name


def test_language_change_rewrites_only_unshared_clips(monkeypatch):
    from sharkyclips.web import app as A
    from sharkyclips.web import easy as E

    p = _project("lang-change")
    write_json_atomic(p.dir / "highlights.json", {"candidates": [
        {"id": "c01", "rank": 1, "publish": {"available": True}},
        {"id": "c02", "rank": 2, "publish": {"available": True}},
        {"id": "c03", "rank": 3, "publish": {"available": False}}]})
    monkeypatch.setattr(E, "is_shared", lambda project, cid: cid == "c01")
    got = {}

    class J:
        def to_dict(self):
            return {"id": "j"}

    def fake(pid, lang=None, force=False, job_id=None, attempt=1, ranks=None, meta_only=False):
        got.update(lang=lang, ranks=ranks, meta_only=meta_only)
        return J()

    monkeypatch.setattr(A, "submit_analyze", fake)
    from fastapi.testclient import TestClient

    r = TestClient(A.app).put(f"/api/projects/{p.id}/content-language", json={"language": "de"})
    assert r.status_code == 200, r.text
    assert got == {"lang": "de", "ranks": [2], "meta_only": True}  # c01 is shared: its texts stay
    assert p.load_meta()["content_language"] == "de"


# ------------------------------------------------------------------ safe titles in every language

@pytest.mark.parametrize("lang", ALL)
def test_safe_titles_are_in_the_clip_language(lang):
    facts = {"events": EVENTS, "terms": [{"term": "Viktor", "kind": "champion"}]}
    got = quality.safe_titles(facts, "skill", lang, n=8)
    assert len(got) >= 3
    for t in got:
        assert not locales.wrong_language(t, lang), (lang, t)
        if lang != "en":
            assert t not in sum(quality.EVENT_TITLES_EN.values(), []) + sum(quality.MOMENT_TITLES_EN.values(), []), t
    for moment in ("fail", "funny", "exciting", "emotional", "rage", "other", None):
        for t in quality.safe_titles({}, moment, lang, n=4):
            assert not locales.wrong_language(t, lang), (lang, moment, t)


@pytest.mark.parametrize("lang", NOT_EN)
def test_every_event_and_moment_has_titles(lang):
    ev = quality.EVENT_TITLES_TR if lang == "tr" else locales.events(lang)
    mo = quality.MOMENT_TITLES_TR if lang == "tr" else locales.moments(lang)
    assert set(quality.EVENT_TITLES_TR) <= set(ev), lang
    assert {"fail", "funny", "skill", "exciting", "emotional", "rage", "other"} <= set(mo), lang
    for heads in list(ev.values()) + list(mo.values()):
        for h in heads:
            assert h.strip() and len(h) <= 60
            assert "{c}" not in h.replace("{c}", "", 1)  # one champion slot at most


@pytest.mark.parametrize("lang", NOT_EN)
def test_three_options_never_fall_back_to_english(lang):
    opts = options.build([], facts={}, moment=None, lang=lang)
    assert len(opts) == 3
    for o in opts:
        assert not locales.wrong_language(o["text"], lang), (lang, o)
        assert o["text"] not in locales.generic("en")  # 1.2.104: the calm English last-resort lines


# ------------------------------------------------------------------ wrong language is refused

@pytest.mark.parametrize("lang", NOT_EN)
def test_english_titles_are_refused(lang):
    caught = [t for t in ENGLISH if locales.wrong_language(t, lang)]
    assert len(caught) >= len(ENGLISH) - 1, (lang, set(ENGLISH) - set(caught))
    errs = quality.problems("WE COULD NOT STOP LAUGHING! 😂", lang=lang, allowed=set(), reliable=None)
    assert errs and "not written in" in errs[0], (lang, errs)


@pytest.mark.parametrize("lang", NOT_EN)
def test_the_title_writer_is_asked_again_for_english(lang):
    check = analyze._titles_script_checker(lang)
    assert check({"titles": [{"text": t} for t in ENGLISH[:5]]})
    own = (quality.MOMENT_TITLES_TR if lang == "tr" else locales.moments(lang))
    texts = [t for v in own.values() for t in v if "{c}" not in t][:5]
    assert check({"titles": [{"text": t} for t in texts]}) == [], (lang, texts)


@pytest.mark.parametrize("lang", NOT_EN)
def test_english_hook_and_description_are_refused(lang):
    hard = analyze._hard_checker(lang)
    assert hard({"hook_text": "I RAN AWAY", "cover_text": "WHAT JUST HAPPENED"})
    desc = analyze._description_checker(lang)
    errs = desc({"description": "We tried to steal the baron. It went wrong. What would you do?"})
    assert any("must be written in" in e for e in errs), (lang, errs)


@pytest.mark.parametrize("lang", NOT_EN)
def test_gate_drops_english_and_fills_in_safe_titles_of_that_language(lang):
    c = {"start": 0.0, "end": 20.0}
    tw = {"titles": [{"text": t + " 🔥", "style": "fact"} for t in ENGLISH[:4]]}
    out = analyze._gate_titles(tw, {"segments": []}, c, lang, "lol", None, {"events": EVENTS, "terms": []}, "skill")
    assert out["titles"], lang
    assert all(t["style"] == "safe" for t in out["titles"]), out["titles"]
    assert all(not locales.wrong_language(t["text"], lang) for t in out["titles"])
    assert len(out["checks"]["quality_rejected"]) == 4


def test_real_turkish_titles_are_not_refused():
    """Turkish titles with gamer words (KANKA, PENTA, KILL, SHUTDOWN) are Turkish."""
    for t in ['"HANİ SEN ÖLDÜN" DEDİ VE PATLATTI! 😂🔥 #Shorts', "KULUZELE DİVE OLDU LAN! SHUTDOWN PATLATTI! 💀",
              "VIKTOR İLE PENTAKILL ATTIM! EKİP ŞOKTA!", "BARONU ALAMADIK!", "KALKAN GELDİ DEDİ AMA ÖLDÜM LAN!"]:
        assert not locales.wrong_language(t, "tr"), t


def test_french_apostrophes_are_fine():
    assert not quality.problems("J'AI VOLÉ LE BARON!", lang="fr", allowed={"baron"}, reliable=None)


# ------------------------------------------------------------------ hashtags and YouTube tags

@pytest.mark.parametrize("lang", NOT_EN)
def test_youtube_tags_are_in_the_clip_language(lang):
    bank = banks.get("lol")
    facts = {"events": [], "terms": [{"term": "Viktor", "kind": "champion"}]}
    tags = banks.build_tags(bank, facts, "funny", lang, channel=["Demo Creator"])
    assert 5 <= len(tags) <= 20, tags
    assert not [t for t in tags if locales.wrong_language(t, lang) and t != "Demo Creator"], (lang, tags)
    if lang != "tr":
        assert not [t for t in tags if locales.foreign_tag(t, lang)], (lang, tags)  # no "lol türkçe"
    if lang not in ("tr",):
        phrases = [p.replace("{game}", "league of legends") for p in locales.TAG_PHRASES[lang]]
        assert set(phrases) & set(tags), (lang, tags)
    assert "demo creator" in [t.casefold() for t in tags]  # the channel stays in every language


def test_channel_hashtag_kept_in_every_language(monkeypatch):
    from sharkyclips.edit import brand

    monkeypatch.setattr(brand, "channel_hashtags", lambda: ["#utkualsirr"])
    for lang in ALL:
        tags, _yt = analyze.clip_tags("gaming", {"id": "lol", "name": "League of Legends"}, {"events": EVENTS},
                                      "skill", lang, [], "League of Legends", [])
        assert tags[0] == "#utkualsirr", (lang, tags)
        hs, _ = analyze.clip_tags("talk", {"id": "generic", "name": ""}, {}, "funny", lang,
                                  ["#FunnyMoments", "#utkualsirr"], "Just chatting", [])
        assert hs[0] == "#utkualsirr"
        if lang != "en":
            assert "#FunnyMoments" not in hs, (lang, hs)


def test_caption_language_is_separate():
    """Changing the content language never changes the captions (default: as spoken)."""
    from sharkyclips.clips import ClipOptions

    config.update(content_language="de", output_language="de")
    assert ClipOptions().subtitle_lang == ""
    assert json.dumps(config.load()).count("subtitle_lang") == 0

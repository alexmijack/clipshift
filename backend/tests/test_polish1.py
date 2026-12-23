"""polish-1 (1.2.81): bugs found by walking through 1.2.80.

A1 swears never in titles / descriptions / hashtags (masked with the bleep detector, also the
   titles an older version wrote), A2 the word fixer never splits English game words or re-cases
   ALL-CAPS words ("KILL" -> "KİL'L"), A3 a clip shared before (another project of the same video,
   or before it was re-made) counts as shared.
"""

from __future__ import annotations

from sharkyclips import history, platforms as PF, vocab
from sharkyclips.titles import style

# ------------------------------------------------------------------ A1 swears


def test_title_masks_two_word_swears_and_misspellings():
    out = style.fix_title('"HELAL LAN LAN!" Mİ PENTA ATTIN SEN AMMINA KOYDUM! (KILL ANI)', "tr")
    assert "AMMINA" not in out and "KOYDUM" not in out and "AMM*NA" in out
    out = style.clean_public_text("BARONU ADAMLAR ALDI AMANA KOYDUM", "tr")
    assert "AMANA" not in out and "KOYDUM" not in out


def test_slurs_and_list_swears_masked_but_real_words_kept():
    assert "ZENCİM" not in style.clean_public_text('"BAŞKA ZENCİM VAR HE?"', "tr")
    assert style.clean_public_text("SİKTİR GİT", "tr") == "S*KTİR GİT"
    # "SIKTIM" in capitals is "sıktım" (I shot): a real word, never masked
    assert style.clean_public_text("SIKTIM KAFASINA", "tr") == "SIKTIM KAFASINA"
    assert style.clean_public_text("Şikayet etti, ana sayfaya bak", "tr") == "Şikayet etti, ana sayfaya bak"
    # idempotent: a masked word stays as it is
    once = style.clean_public_text("amına koydum", "tr")
    assert style.clean_public_text(once, "tr") == once


def test_stored_titles_are_cleaned_when_read_and_clean_title_leads():
    from sharkyclips.web import state

    hl = {"candidates": [{"id": "c01", "publish": {
        "language": "tr",
        "titles": ['"HELAL LAN!" SEN AMMINA KOYDUM! (KİL\'L ANI) 🔥😂 #Shorts', "PENTA ATTIM! 🔥 #Shorts"],
        "description": "Selamlar! Orospu çocuğu dedi.", "hashtags": ["#lol", "#AmınaKoyim", "#Shorts"]}}]}
    pub = state.clean_publish_texts(hl)["candidates"][0]["publish"]
    assert pub["titles"][0] == "PENTA ATTIM! 🔥 #Shorts"  # the title without a swear is the one used
    assert "KILL ANI" in pub["titles"][1] and "AMMINA" not in pub["titles"][1]
    assert "Orospu" not in pub["description"]
    assert "#AmınaKoyim" not in pub["hashtags"] and "#lol" in pub["hashtags"]


def test_tiktok_and_instagram_captions_never_carry_shorts():
    for p in ("tiktok", "reels"):
        text = PF.caption(p, "BAŞLIK! 🔥 #Shorts", "Açıklama #shorts", ["#Shorts", "#lol", "#YouTubeShorts"])
        assert "#shorts" not in text.lower() and "#lol" in text
    assert "#Shorts" in PF.caption("youtube", "BAŞLIK! 🔥 #Shorts", "Açıklama", ["#Shorts"])


# ------------------------------------------------------------------ A2 word fixer


def test_wrong_apostrophes_in_titles_are_joined():
    names = {"viktor"}
    assert "KILL ANI" in style.fix_title("PENTA ATTIN (KİL'L ANI)", "tr", names=names)
    assert style.fix_title("VİK'TOR ÖLDÜ", "tr", names=names).startswith("VİKTOR ÖLDÜ")
    assert style.fix_title("ÇOCUK'LAR GELDİ", "tr").startswith("ÇOCUKLAR GELDİ")
    # real endings after names stay
    assert "DELTA FORCE'TA" in style.fix_title("Delta Force'ta clutch", "tr")
    assert "YASUO'YU" in style.fix_title("Yasuo'yu öldürdüm", "tr")
    assert "VİKTOR'LA" in style.fix_title("Viktor'la penta", "tr", names=names)
    assert "KILL'İN" in style.fix_title("KILL'İN ARDINDAN", "tr")


def test_all_caps_words_are_never_split_or_recased():
    assert style.fix_apostrophes("KILLLE ALDIM") == "KILLLE ALDIM"
    assert style.fix_apostrophes("killle aldım") == "kill'le aldım"
    v = vocab.build("lol", "tr")
    assert v.correct_word("KILL") == "KILL"
    assert v.correct_word("kill") == "kill"
    assert v.correct_word("VİKTOR") == "VİKTOR"
    assert v.correct_word("VİKTORU") == "VİKTORU"  # no guessing on CAPITALS (it has an ending)
    v = vocab.build("valorant", "tr")
    assert v.correct_word("reinayı") == "Reyna'yı"  # lowercase Turkish names still get their apostrophe
    assert v.correct_word("REINA") == "REINA"


def test_every_stylesheet_is_still_imported():
    """polish-1: share.css came only with the top bar's uploads pill; removing the pill left the whole
    share board without styles (the layout check did not notice). Every src/*.css needs an importer."""
    from pathlib import Path

    src = Path(__file__).resolve().parents[2] / "frontend" / "src"
    code = "\n".join(p.read_text(encoding="utf-8") for p in src.rglob("*.ts*") if "locales" not in p.parts)
    missing = [c.name for c in src.rglob("*.css") if f'{c.name}"' not in code]
    assert not missing, missing


def test_english_game_words_in_capitals_keep_a_plain_i():
    """Real data (viktor penta, stored title): "PENTA'DAN SONRA KİLLERİ SAYDIK" (Turkish upper-casing)."""
    assert style.clean_public_text("PENTA'DAN SONRA KİLLERİ SAYDIK!", "tr") == "PENTA'DAN SONRA KILL'LERİ SAYDIK!"
    assert style.clean_public_text("KİLL ALDIM, PENTAKİLL GELDİ", "tr") == "KILL ALDIM, PENTAKILL GELDİ"
    assert "KILL'LERİ" in style.fix_title("pentadan sonra killeri saydık", "tr")
    for keep in ("KILLER INSTINCT", "ACELE ETME", "KILL'İN ARDINDAN", "DOUBLE KILL YEDİ"):
        assert style.clean_public_text(keep, "tr") == keep, keep
    assert style.fix_apostrophes("acele etme") == "acele etme"  # a Turkish word, not "ace'le"
    once = style.clean_public_text("KİLLERİ SAYDIK", "tr")
    assert style.clean_public_text(once, "tr") == once  # idempotent (applied on every load)


# ------------------------------------------------------------------ A3 shared before


CANDS = [
    {"id": "c01", "start": 100.0, "end": 130.0, "text": "helal lan penta mı attı", "publish": {"titles": ["PENTA!"]}},
    {"id": "c02", "start": 200.0, "end": 230.0, "text": "Orospu çözüyor seni. Bu ne oğlum ya? Herkesin ölçüsü var",
     "publish": {"titles": ["HERKESİN ÖLÇÜSÜ"]}},
    {"id": "c09", "start": 300.0, "end": 330.0, "text": "Abi yemin ediyorum şirketin oyunu ya.", "publish": {"titles": []}},
]


def _post(**kw):
    return {"platform": "youtube", "project_id": "old-project", "clip_id": "c05", "title": "", "url": "u", **kw}


def test_old_posts_match_by_quote_time_or_id():
    posts = [
        _post(title='"BU NE OĞLUM YA?" SHUTDOWN\'DAN SONRA ÖFKE PATLAMASI! 😱💀 #Shorts'),
        _post(title='BU OYUNCU GELECEK Mİ? "ŞİRKETİN OYUNU YA" DEDİ! 🔥😂 #Shorts', platform="tiktok"),
        _post(title="anything", start=95.0, end=125.0, clip_id="c07"),  # since 1.2.81: by place in the video
        _post(title="mine", project_id="here", clip_id="c09", platform="reels"),
        _post(title='"NOTHING LIKE THIS" AT ALL', clip_id="c12"),  # matches nothing
    ]
    got = history.match_posts(posts, CANDS, "here")
    assert set(got) == {"c01", "c02", "c09"}
    assert set(got["c09"]) == {"tiktok", "reels"}
    assert got["c02"]["youtube"]["title"].startswith('"BU NE')


def test_shared_clip_counts_as_shared_on_the_board(monkeypatch, tmp_path):
    from sharkyclips.web import multipost as M

    monkeypatch.setattr(history, "shared_clips", lambda project: {"c02": {"youtube": {"url": "https://youtu.be/x",
                                                                                     "at": "2026-11-22T20:00:00+00:00"}}})
    states = {"youtube": {"platform": "youtube", "status": "idle"}, "tiktok": {"platform": "tiktok", "status": "idle"},
              "reels": {"platform": "reels", "status": "idle"}, "facebook": {"platform": "facebook", "status": "idle"}}
    out = M._history_overlay(object(), "c02", states)
    assert out["youtube"]["status"] == "published" and out["youtube"]["url"] == "https://youtu.be/x"
    assert out["tiktok"]["status"] == "idle"
    from sharkyclips.web import share

    assert share._status(out)["kind"] == "shared"


# ------------------------------------------------------------------ A5 no re-render on open


def test_opening_an_old_project_never_remakes_clips_that_have_a_video(monkeypatch):
    """viktor penta: opening a project made with an older version showed "Preparing clips 3%" and
    re-made every clip (an update had changed a default / the swear inputs)."""
    from test_publishing import _client, _project

    from sharkyclips.web import app as A, state

    project = _project("polish-open-old", 3)
    (project.dir / "clips").mkdir(exist_ok=True)
    for i, (s, e) in enumerate([(1.0, 6.0), (8.0, 13.0)], start=1):  # c01, c02: made by an older version
        f = f"0{i}_c0{i}.mp4"
        (project.dir / "clips" / f).write_bytes(b"\0" * 2000)
        state.save_clip(project, f"c0{i}", {"file": f, "id": f"c0{i}", "start": s, "end": e, "options": {},
                                           "bleep_fp": "old", "edit_fp": "old", "rendered_at": "2026-11-01T00:00:00+00:00"})
    made: list[str] = []

    class _J:
        blocked = False
        status = "queued"

    monkeypatch.setattr(A, "submit_render_clip", lambda pid, cid, *a, **k: made.append(cid) or _J())
    from sharkyclips import easy as E

    E.save(project, easy=True, created_at="2026-11-01T00:00:00+00:00")  # an old project Easy made itself
    with _client() as c:
        v = c.post(f"/api/easy/projects/{project.id}/prepare").json()
    assert made == ["c03"] and v["queued"] == ["c03"]  # only the clip without a video
    cards = {x["id"]: x for x in v["clips"]}
    assert cards["c01"]["render"]["status"] == "ready" and cards["c01"]["render"]["outdated"] is True


def test_a_project_made_elsewhere_makes_nothing_when_opened_in_easy(monkeypatch):
    """Real data (polish-1): 8 projects made in Pro mode / for a full video, opened in Easy mode for the
    first time, queued ~50 renders. Opening (once or again) makes nothing; Share makes the video."""
    from test_publishing import _client, _project

    from sharkyclips import easy as E
    from sharkyclips.web import app as A

    project = _project("polish-open-pro", 3)
    made: list[str] = []
    monkeypatch.setattr(A, "submit_render_clip", lambda pid, cid, *a, **k: made.append(cid))
    with _client() as c:
        for _ in range(2):
            v = c.post(f"/api/easy/projects/{project.id}/prepare").json()
            assert v["queued"] == [] and v["state"] == "ready" and len(v["clips"]) == 3
            assert all(x["render"]["status"] == "waiting" for x in v["clips"])
    assert made == [] and E.load(project)["easy"] is True


# ------------------------------------------------------------------ publish queue removed (1.2.81)


def test_publish_queue_posts_move_into_the_history_once(monkeypatch, tmp_path):
    import json

    monkeypatch.setenv("SHARKYCLIPS_QUEUE_HOME", str(tmp_path))
    cal = {"version": 1, "entries": [
        {"id": "a", "platform": "tiktok", "status": "published", "source": "pq-proj:c02", "title": "PENTA!",
         "url": "https://www.tiktok.com/@me/video/1"},
        {"id": "b", "platform": "instagram", "status": "scheduled", "source": "pq-proj:c03", "title": "Later"},
        {"id": "c", "platform": "tiktok", "status": "pending", "source": "pq-proj:c04", "title": "never posted"},
        {"id": "d", "platform": "youtube", "status": "failed", "source": "pq-proj:c05", "title": "failed"},
    ]}
    (tmp_path / "takvim.json").write_text(json.dumps(cal), encoding="utf-8")
    old = history.load()
    try:
        history._save({**old, "queue_imported": False})
        assert history.import_publish_queue() == 2
        rows = [p for p in history.load()["posts"] if p.get("project_id") == "pq-proj"]
        assert {(p["clip_id"], p["platform"]) for p in rows} == {("c02", "tiktok"), ("c03", "reels")}
        assert history.import_publish_queue() == 0  # only once
        assert json.loads((tmp_path / "takvim.json").read_text(encoding="utf-8")) == cal  # the file is only read
    finally:
        history._save(old)


# ------------------------------------------------------------------ B5 first person descriptions


def test_descriptions_in_the_third_person_are_sent_back():
    ok = "Viktor geçtim, penta attım, arkadaşım K/D/A'ma laf soktu. Sizce hak etmiş miyim?"
    assert style.person_problem(ok, "tr") is None
    assert style.person_problem("Bu maçta yayıncı inanılmaz bir penta atıyor ve chat çıldırıyor. Sizce nasıl?", "tr")
    assert style.person_problem("Takım bir anda dağılıyor ve herkes çıldırıyor. Son saniyede maç dönüyor.", "tr")
    assert style.person_problem("The streamer pulls off a crazy clutch. Would you?", "en")
    assert style.person_problem("I pulled off a crazy clutch with no armor. Would you?", "en") is None
    # another player may still be "o": only the creator must not be described from outside
    assert style.person_problem("Karşıdaki oyuncu beni görmedi, arkasından girdim. Sizce şanslı mıydım?", "tr") is None

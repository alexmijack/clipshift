"""1.2.120: the words on a clip's cover are ALWAYS its title right now.

The AI wrote short cover words once, next to its first titles ("BLACK VERSİYON!"); after another title was
tapped, written again or typed, the cover still showed those old words. Now every way out (YouTube, the
user's own Zernio / Upload-Post key, download / helped, the full tools) makes its cover from the current
title, a new title is a new cover file (never the old cached one), and on Zernio the post itself is asked
whether it kept our cover picture.
"""

from __future__ import annotations

import pytest

from sharkyclips import cover
from sharkyclips.project import read_json, write_json_atomic
from test_multipost import _client as _plain_client, _rendered
from test_publishing import _client, _idle, _project, _wait, cfg, yt  # noqa: F401 - fixtures
from test_service_share import _one, fake  # noqa: F401 - fixture
from test_title_options import OPTS, _with_options

OLD = "BLACK VERSİYON!"


@pytest.fixture
def made(monkeypatch):
    """Every cover made: (kind, frame, text, file). The real renderer still draws it."""
    seen: list[tuple] = []
    real = cover.make_cover

    def spy(project, cand, facecam, kind, text, frame="wide", lang=None, **kw):
        path = real(project, cand, facecam, kind, text, frame, lang, **kw)
        seen.append((kind, frame, text, path.name))
        return path

    monkeypatch.setattr(cover, "make_cover", spy)
    return seen


def _old_cover_words(project, cid="c01"):
    hl = read_json(project.dir / "highlights.json")
    for c in hl["candidates"]:
        if c["id"] == cid:
            c["publish"]["cover_text"] = OLD  # what the AI wrote once, next to its first titles
    write_json_atomic(project.dir / "highlights.json", hl)


def _thumb(c, project, made, cid="c01"):
    r = c.get(f"/api/projects/{project.id}/clips/{cid}/thumbnail.jpg?kind=cover")
    assert r.status_code == 200, r.text
    return made[-1]


def test_cover_words_are_the_title_without_emoji_or_hashtags():
    assert cover.words_of("EJDER İÇİN KAVGA ÇIKTI! ⚔️") == "EJDER İÇİN KAVGA ÇIKTI!"
    assert cover.words_of("Huge play 🔥 #Shorts #gaming") == "Huge play"
    long = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
    w = cover.words_of(long, 30)
    assert len(w) <= 30 and long.startswith(w) and not w.endswith(" ") and long[len(w)] == " "  # cut between words
    assert cover.words_of("") == ""


def test_the_cover_follows_every_title_change(made):
    project = _project("pub-cov-title", 2)
    _with_options(project)
    _old_cover_words(project)
    with _client() as c:
        kind, frame, text, first = _thumb(c, project, made)
        assert (frame, text) == ("tall", cover.words_of(OPTS[0]["text"])) and OLD not in text
        # one of the 3 options tapped
        c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 2})
        _, _, text, second = _thumb(c, project, made)
        assert text == cover.words_of(OPTS[2]["text"]) and second != first  # a new cover, not the cached one
        # typed by hand
        c.put(f"/api/publish/{project.id}/c01", json={"drafts": {"youtube": {"title": "EJDER İÇİN KAVGA ÇIKTI! ⚔️"}}})
        _, _, text, third = _thumb(c, project, made)
        assert text == "EJDER İÇİN KAVGA ÇIKTI!" and third not in (first, second)
        # written again: new options, the typed title let go -> the new option 1
        c.put(f"/api/publish/{project.id}/c01", json={"drafts": {"youtube": {"title": None}}})
        new = [{"text": "YEPYENİ BAŞLIK GELDİ! 🔥", "style": "punchy"}] + OPTS[1:]
        _with_options(project, opts=new)
        from sharkyclips import easy as E

        E.set_clip_prefs(project, "c01", title=None)
        _, _, text, _f = _thumb(c, project, made)
        assert text == "YEPYENİ BAŞLIK GELDİ!"
    assert all(OLD not in t for _k, _fr, t, _p in made)


def test_download_and_the_full_tools_use_the_current_title(made, tmp_path):
    from sharkyclips.web import app as A, easy as WE, publishing as WP

    project = _project("pub-cov-pro", 2)
    _old_cover_words(project)
    _rendered(project, "c01")
    with _client() as c:
        c.put(f"/api/publish/{project.id}/c01", json={"drafts": {"youtube": {"title": "Ejder kavgası 🐉"}}})
        WE.download(project, "c01", tmp_path / "dl")
        assert made[-1][2] == "Ejder kavgası"
        assert all(OLD not in t for _k, _fr, t, _p in made)
        # the full tools: the Cover text field shows the title, and keeps following it
        v = c.get(f"/api/library/{project.id}/c01/setup").json()
        assert v["meta"]["cover"]["text"] != OLD and v["meta"]["cover"]["own"] is False
        meta = {**v["meta"], "title": "Ejder için kavga çıktı"}
        r = c.put(f"/api/library/{project.id}/c01", json={"meta": meta})  # cover text left as shown
        assert r.status_code == 200, r.text
        cand = A._cand(project, "c01")
        saved = r.json()["meta"]
        assert saved["cover"]["own"] is False and WP._cover_words(project, cand, saved) == "Ejder için kavga çıktı"
        sig1 = WP._prep_sig(project, cand, {**saved, "cover": {**saved["cover"], "burn": True}}, "auto")
        sig2 = WP._prep_sig(project, cand, {**saved, "title": "Başka", "cover": {**saved["cover"], "burn": True}}, "auto")
        assert sig1 != sig2  # a burned-in cover is made again for a new title
        # your own cover words win (and stay when the title changes)
        r = c.put(f"/api/library/{project.id}/c01", json={"meta": {**saved, "cover": {**saved["cover"], "text": "KENDİ YAZIM"}}})
        saved = r.json()["meta"]
        assert saved["cover"]["own"] is True
        assert WP._cover_words(project, cand, {**saved, "title": "Yine başka"}) == "KENDİ YAZIM"
        # emptied: back to the title
        r = c.put(f"/api/library/{project.id}/c01", json={"meta": {**saved, "cover": {**saved["cover"], "text": ""}}})
        assert r.json()["meta"]["cover"]["own"] is False


@pytest.mark.parametrize("drop", [False, True])
def test_zernio_gets_the_current_title_cover_and_it_is_checked(fake, made, drop):  # noqa: F811
    project = _project(f"pub-cov-zern-{int(drop)}", 2)
    _with_options(project)
    _old_cover_words(project)
    _rendered(project, "c01")
    fake.state["drop_cover"] = drop
    c = _plain_client()  # the service tests' client (the share's own startup runs)
    c.post(f"/api/easy/clips/{project.id}/c01/title-pick", json={"pick": 1})
    recs = _one(c, project, ["reels", "tiktok"])
    want = cover.words_of(OPTS[1]["text"])
    for p in ("reels", "tiktok"):
        r = recs[p]
        assert r["status"] == "published", r
        s = r["service"]
        assert s["cover_words"] == want
        assert s["cover_check"] == ("missing" if drop else "applied")
    sent = [b["platforms"][0]["platformOptions"].get("thumbnailUrl") for b in fake.state["bodies"]]
    assert all(sent), "the cover picture went with every post"
    assert any(t == want and fr == "tall" for _k, fr, t, _p in made) and all(OLD not in t for _k, _fr, t, _p in made)


def test_cover_check_reads_zernios_answer():
    from sharkyclips import services as SV

    sent = {"thumbnailUrl": "https://media.zernio.com/temp/up2"}
    assert SV.cover_check(sent, {"thumbnailUrl": "https://media.zernio.com/temp/up2"}) == "applied"
    assert SV.cover_check(sent, {"instagramThumbnail": "https://media.zernio.com/temp/up2"}) == "applied"
    assert SV.cover_check(sent, {"thumbOffset": 0}) == "missing"
    assert SV.cover_check(sent, None) == "unknown"
    assert SV.cover_check({"thumbOffset": 1200}, {"thumbOffset": 1200}) == "frame"


def test_a_queued_burned_short_is_not_made_again_for_nothing(made):
    from sharkyclips.web import app as A, publishing as WP

    project = _project("pub-cov-burn", 1)
    cand = A._cand(project, "c01")
    old = {"title": "Huge play 1", "cover": {"kind": "peak", "text": "Huge play 1", "burn": True}}
    before_120 = {"kind": "peak", "text": "Huge play 1", "burn": True}
    assert WP._burn_sig(project, cand, old) == before_120  # same words: the old signature, no new render
    assert WP._burn_sig(project, cand, {**old, "title": "New title"})["words"] == "New title"


def test_the_new_title_typed_into_the_cover_field_keeps_following_the_title():
    from sharkyclips.web import app as A, publishing as WP

    project = _project("pub-cov-own", 1)
    cand = A._cand(project, "c01")
    old = {"title": "Huge play 1", "cover": {"kind": "peak", "text": "Huge play 1", "own": False}}
    new = {"title": "Ejder kavgası", "cover": {"kind": "peak", "text": "Ejder kavgası", "own": False}}
    assert WP._cover_own(project, cand, old, new)["cover"]["own"] is False
    typed = {**new, "cover": {**new["cover"], "text": "BENİM KAPAĞIM"}}
    assert WP._cover_own(project, cand, old, typed)["cover"]["own"] is True

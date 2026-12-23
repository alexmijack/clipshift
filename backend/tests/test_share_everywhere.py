"""1.2.116 "Share everywhere": one press for YouTube, Instagram, Facebook and TikTok.

* every platform goes by itself where an account is connected, the helped way where not; one that says no never
  stops the others; pressing again never sends a clip twice
* owner mode: with the Meta app's keys Connect shows without any switch; an access that already belongs to that app
  counts as connected; Meta's refusal is told as "waiting for the approval"
* helped sharing: the text, the file and the upload page together, never a page alone
"""

from __future__ import annotations

import json

import pytest

from fake_platforms import FB_IG_ID, FB_TOKEN, PAGE_ID
from sharkyclips import config, official, platforms as PF
from sharkyclips.errors import ClipShiftError
from test_multipost import _client, _rec, _rendered
from test_one_click_publish import _connect_tiktok, _drive_yt, _q, platforms_fake  # noqa: F401
from test_publishing import _idle, _project, _ready, _wait, cfg, yt  # noqa: F401

SOCIAL = ("reels", "facebook", "tiktok")


@pytest.fixture
def helped(monkeypatch, tmp_path):
    """What helped sharing does on the computer is written down here instead (page, file, text)."""
    log = tmp_path / "helped.jsonl"
    monkeypatch.setenv("SHARKYCLIPS_HELP_LOG", str(log))
    return lambda: [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


@pytest.fixture
def owner(platforms_fake, monkeypatch):  # noqa: F811
    """The build has the Meta keys, nothing is switched on, no environment variable."""
    monkeypatch.delenv("SHARKYCLIPS_OFFICIAL_API", raising=False)
    for p in SOCIAL:
        PF.forget(p)
    PF._connect_note.clear()
    PF._last_for.clear()
    platforms_fake.state["calls"].clear()
    yield platforms_fake
    for p in SOCIAL:
        PF.forget(p)
    PF._connect_note.clear()
    config.update(ui_language=None)


def _connect_meta(c, fake, name="reels", code="AQB1"):
    r = c.post(f"/api/platforms/{name}/official/connect", json={"open": False})
    assert r.status_code == 200, r.text
    fake.state["fb_codes"][code] = True
    return c.get("/api/platforms/reels/callback", params={"code": code, "state": _q(r.json()["url"])["state"]})


def _everywhere(c, project, cids=("c01",)) -> dict:
    from sharkyclips.web import share as S

    r = c.post(f"/api/share/{project.id}/publish", json={"clips": list(cids), "platforms": [], "everywhere": True, "undo_s": 0})
    assert r.status_code == 200, r.text
    S.wait_batch(project.id, 60)
    return r.json()


def _done(project, cid="c01"):
    _drive_yt()
    _wait(_idle, 60)
    return {p: _rec(project, cid, p) for p in SOCIAL}


def test_owner_mode_connect_shows_without_a_switch_and_one_sign_in_serves_both(owner):
    owner.state.update(fb_pages="pages", fb_page_post=True)
    c = _client()
    simple = c.get("/api/accounts/simple").json()
    for p in ("reels", "facebook"):
        assert simple[p]["can_connect"] and not simple[p]["connected"] and simple[p]["approved"] is False
    assert not simple["tiktok"]["can_connect"]  # TikTok has no "people with a role" way: its switch decides
    page = _connect_meta(c, owner)
    assert "connected" in page.text, page.text
    simple = c.get("/api/accounts/simple").json()
    assert simple["reels"]["connected"] and simple["facebook"]["connected"]
    assert simple["facebook"]["account"] == "Demo Page" and PF.mode("facebook") == PF.mode("reels") == "api"
    # the two share one access at Meta: it ends with the last of them
    PF.forget("facebook", everything=False)
    assert owner.state["fb_revokes"] == 0 and PF.connected("reels")
    PF.forget("reels", everything=False)
    assert owner.state["fb_revokes"] == 1


def test_one_press_goes_to_all_four(yt, owner, helped, monkeypatch):  # noqa: F811
    owner.state.update(fb_pages="pages", fb_page_post=True)
    c = _client()
    _connect_meta(c, owner)
    assert PF.mode("tiktok") in ("semi", "assist")
    config.update(platform_modes={"tiktok": "semi"})
    project = _project("pub-every", 2)
    _rendered(project, "c01")
    _ready(project, "c01")
    b = _everywhere(c, project)
    assert b["batch"]["rows"][0]["platforms"] == ["youtube", "tiktok", "reels", "facebook"]
    recs = _done(project)
    assert len(yt.videos) == 1
    assert recs["reels"]["status"] == "published" and recs["reels"]["url"], recs["reels"]
    assert recs["facebook"]["status"] == "published" and recs["facebook"]["url"].startswith("https://www.facebook.com/reel/")
    post = owner.state["fb_posts"][0]
    assert post["state"] == "PUBLISHED" and "#" in post["description"] and post["bytes"] > 1000
    up = next(iter(owner.state["ig_uploads"].values()))["form"]
    assert "#" in up["caption"] and int(up["thumb_offset"]) >= 0  # text, hashtags and the cover frame
    # TikTok isn't connected: ready, and one call does the whole helped step
    assert recs["tiktok"]["status"] == "ready" and helped() == []
    r = c.post(f"/api/publish/{project.id}/c01/help/tiktok")
    assert r.status_code == 200, r.text
    (h,) = helped()
    assert h["page"] == "https://www.tiktok.com/tiktokstudio/upload" and h["file_there"] and "#" in h["text"]
    # once more: nothing goes out twice
    c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": [], "everywhere": True, "undo_s": 0})
    _done(project)
    assert len(yt.videos) == 1 and len(owner.state["ig_posts"]) == 1 and len(owner.state["fb_posts"]) == 1


@pytest.mark.parametrize("bad", ["youtube", "reels", "facebook"])
def test_one_platform_says_no_and_the_others_go(yt, owner, helped, monkeypatch, bad):  # noqa: F811
    from sharkyclips import fbpage
    from sharkyclips.web import multipost as M

    owner.state.update(fb_pages="pages", fb_page_post=True)
    c = _client()
    _connect_meta(c, owner)
    config.update(platform_modes={"tiktok": "semi"})
    project = _project("pub-every-bad", 2)
    _rendered(project, "c01")
    _ready(project, "c01")
    if bad == "facebook":
        owner.state["fb_fail_post"] = 9
    elif bad == "reels":
        def no(*a, **k):
            raise PF.PlatformError("Instagram said no.", "Try again later.", "reels", "x", "fatal")
        monkeypatch.setattr(M, "_run_reels", no)
    else:  # YouTube fails right at the start, before anything is queued
        monkeypatch.setattr(M, "_youtube_start", lambda *a, **k: (_ for _ in ()).throw(ClipShiftError("YouTube said no.", "Wait.")))
    _everywhere(c, project)
    recs = _done(project)
    good = {"youtube": len(yt.videos) == 1, "reels": recs["reels"].get("status") == "published",
            "facebook": recs["facebook"].get("status") == "published", "tiktok": recs["tiktok"].get("status") == "ready"}
    assert good == {**dict.fromkeys(good, True), bad: False}, recs
    board = c.get(f"/api/share/{project.id}").json()
    card = next(x for x in board["clips"] if x["id"] == "c01")
    if bad == "youtube":  # told per platform on the result screen
        assert board["batch"]["rows"][0]["left"]["youtube"]["message"] == "YouTube said no."
    else:
        assert card["posts"][bad]["status"] == "failed" and card["posts"][bad]["error"]["message"]
    assert fbpage.REEL_MAX_S == 90.0


def test_a_platform_that_cant_take_the_clip_stays_back_with_the_reason(yt, owner, monkeypatch):  # noqa: F811
    from sharkyclips.web import multipost as M

    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "tiktok,reels,facebook")  # TikTok connected: it asks who may see it
    c = _client()
    _connect_tiktok(c, owner)
    real = M.problems

    def long_one(project, cand, targets, *a, **k):
        out = real(project, cand, targets, *a, **k)
        return [*out, M._problem("reels", "too_long", None, dur=1000, max=900)] if "reels" in targets else out

    monkeypatch.setattr(M, "problems", long_one)
    _connect_meta(c, owner, code="AQB9")
    project = _project("pub-every-left", 2)
    _rendered(project, "c01")
    _ready(project, "c01")
    plan = c.post(f"/api/share/{project.id}/plan", json={"clips": ["c01"], "platforms": [], "everywhere": True}).json()
    row = plan["rows"][0]
    assert row["left"]["reels"]["code"] == "too_long" and "tiktok" in row["left"]
    assert {x["platform"] for x in row["platforms"]} == {"youtube", "facebook"} and plan["problems"] == 0
    _everywhere(c, project)
    _done(project)
    assert len(yt.videos) == 1 and not owner.state["ig_posts"] and not owner.state["tiktok_posts"]


def test_an_access_of_our_own_app_is_taken_over_without_a_new_sign_in(owner):
    tok = {"access_token": FB_TOKEN, "graph": "facebook", "user_id": FB_IG_ID, "account": "democreator48", "expires_at": 0}
    PF.save_token("reels", tok)
    config.update(platform_modes={"reels": "semi"})  # what was picked before
    assert PF.mode("reels") == "semi"
    assert PF.adopt_official() and PF.mode("reels") == "api" and PF.simple("reels")["connected"]
    # somebody else's app: asked once, nothing changes
    PF.save_token("reels", tok)
    owner.state["fb_app_id"] = "another-app"
    assert not PF.adopt_official() and PF.mode("reels") == "semi"
    n = len(owner.state["fb_calls"])
    assert not PF.adopt_official() and len(owner.state["fb_calls"]) == n


def test_meta_refuses_an_account_without_a_role(owner):
    c = _client()
    config.update(ui_language="tr")
    q = _q(c.post("/api/platforms/reels/official/connect", json={"open": False}).json()["url"])
    page = c.get("/api/platforms/reels/callback", params={"code": "REFUSED", "state": q["state"]})  # Meta gives no access
    assert "Meta onayı bekleniyor, yardımlı paylaşım kullanılıyor." in page.text
    a = c.get("/api/accounts/simple").json()["reels"]
    assert not a["connected"] and a["note"]["message"].startswith("Meta onayı bekleniyor")
    assert PF.mode("reels") in ("semi", "assist")  # the helped way
    # Meta's "this app isn't available" page never comes back: Cancel says the same
    PF._connect_note.clear()
    c.post("/api/platforms/facebook/official/connect", json={"open": False})
    a = c.post("/api/platforms/facebook/official/giveup").json()
    assert a["note"]["message"].startswith("Meta onayı bekleniyor") and PF.mode("facebook") == "semi"
    # connected as a tester but without any Page: said in plain words
    owner.state.update(fb_pages="assigned")
    page = _connect_meta(c, owner, "facebook", "AQB3")
    assert "Bağlı bir Facebook Sayfası yok" in page.text


@pytest.mark.parametrize("platform,page", [
    ("reels", "https://www.instagram.com/"), ("facebook", "https://www.facebook.com/reels/create"),
    ("tiktok", "https://www.tiktok.com/tiktokstudio/upload")])
def test_helped_sharing_is_never_an_empty_page(cfg, helped, monkeypatch, platform, page):  # noqa: F811
    monkeypatch.setattr(official, "FILE", "no_such_official_apps.json")
    for p in SOCIAL:
        PF.forget(p)
    config.update(platform_modes={"tiktok": "semi", "reels": "semi"})
    project = _project("pub-helped", 2)
    _rendered(project, "c01")
    c = _client()
    r = c.post(f"/api/publish/{project.id}/c01/help/{platform}")  # no file yet: nothing opens
    assert r.status_code == 400 and helped() == []
    c.post(f"/api/publish/{project.id}/c01", json={"platforms": [platform], "when": "now"})
    _wait(_idle, 60)
    assert helped() == []  # making the file opens nothing by itself either
    r = c.post(f"/api/publish/{project.id}/c01/help/{platform}").json()
    (h,) = helped()
    assert h["page"] == page and h["file_there"] and h["text"] == r["caption"] and "#" in h["text"]
    config.update(platform_modes={})


@pytest.mark.parametrize("v6,v4,stalls", [("hangs", "loads", True), ("loads", "loads", False), ("none", "loads", False),
                                          ("hangs", "none", False)])
def test_a_page_this_connection_cant_load_is_noticed(monkeypatch, v6, v4, stalls):
    from sharkyclips.web import helped as H

    fam: list = []

    class Sock:
        def __init__(self, family, *_):
            self.how, self.n = (v6 if family == H.socket.AF_INET6 else v4), 0
            fam.append(family)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def settimeout(self, _):
            pass

        sendall = settimeout

        def connect(self, _):
            if self.how == "none":
                raise ConnectionRefusedError

        def recv(self, _):
            self.n += 1
            if self.n == 1:
                return b"x" * 50_000
            if self.how == "hangs":
                raise TimeoutError
            return b""

    monkeypatch.setattr(H.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("x", 443))])
    monkeypatch.setattr(H.socket, "socket", Sock)
    monkeypatch.setattr(H.ssl, "create_default_context", lambda: type("C", (), {"wrap_socket": lambda self, s, **k: s})())
    assert H.page_stalls("https://www.instagram.com/") is stalls
    assert fam[0] == H.socket.AF_INET6


def test_the_text_reaches_the_clipboard_call_with_every_letter(monkeypatch):
    from sharkyclips.web import helped as H

    got = []
    monkeypatch.setattr(H.sys, "platform", "darwin")
    monkeypatch.setattr(H.os, "name", "posix")
    monkeypatch.setattr(H.subprocess, "run", lambda cmd, input=None, **k: got.append((cmd, input.decode("utf-8"))) or type("R", (), {"returncode": 0})())
    assert H.copy_text("Şahane ğüç 🔥\n\n#oyun") and got == [(["pbcopy"], "Şahane ğüç 🔥\n\n#oyun")]


def test_long_clips_go_to_the_page_as_a_video(yt, owner, monkeypatch):  # noqa: F811
    from sharkyclips import fbpage

    monkeypatch.setattr(fbpage, "REEL_MAX_S", 0.5)
    owner.state.update(fb_pages="pages", fb_page_post=True)
    c = _client()
    _connect_meta(c, owner, "facebook")
    project = _project("pub-fb-long", 2)
    _rendered(project, "c01")
    c.post(f"/api/publish/{project.id}/c01", json={"platforms": ["facebook"], "when": "now"})
    _wait(_idle, 60)
    assert _rec(project, "c01", "facebook")["status"] == "published" and not owner.state["fb_reels"]
    assert ("POST", f"/v27.0/{PAGE_ID}/videos") in owner.state["calls"]

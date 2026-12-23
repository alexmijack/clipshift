"""Phase 3 (1.2.103) one-click "Share everywhere":

* one Share press: the fake YouTube gets exactly one upload, TikTok's and Instagram's upload pages
  open filled in (assisted upload, the person presses Post), and YouTube never waits for them
* YouTube's sign-in: renewed in the background; when Google ends it (7 days in "Testing", access
  removed) a share waits in the queue - never a silent failure - and goes up by itself after the
  one-click reconnect
* ClipShift' own TikTok / Instagram apps (official.py): off = nothing talks to the platforms and
  the simple Settings say "Not connected"; on = connect (platform page -> Allow), post, status
  checks, refusals and token refresh end to end against the fake servers
"""

from __future__ import annotations

import json
import sys
import time
from urllib.parse import parse_qs, urlparse

import pytest

from fake_platforms import FakePlatforms
from sharkyclips import assist, config, official, platforms as PF, publishing as P, youtube
from sharkyclips.errors import ClipShiftError
from test_multipost import _client, _rec, _rendered
from test_publishing import _clean_projects, _drive, _idle, _project, _ready, _wait, cfg, yt  # noqa: F401


def _q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


@pytest.fixture
def browser(monkeypatch, tmp_path, cfg):  # noqa: F811
    """An installed browser the assisted upload can fill in; opening a page is only recorded."""
    from sharkyclips.web import assist_api as AA

    monkeypatch.setenv("SHARKYCLIPS_ASSIST_BROWSER", f"edge={sys.executable}")
    monkeypatch.delenv("SHARKYCLIPS_ASSIST_DEFAULT", raising=False)
    monkeypatch.setenv("SHARKYCLIPS_DOWNLOADS", str(tmp_path / "dl"))
    PF._assist_cache.update(at=0.0)
    opened: list[str] = []
    monkeypatch.setattr(assist, "open_url", lambda url, key=None: opened.append(url) or
                        {"browser": key or "edge", "name": "Microsoft Edge", "fills": True})
    monkeypatch.setattr(assist, "pause_s", lambda: 0)
    AA.reset_for_tests()
    assist.save_state(last_done={}, seen={})
    for p in ("tiktok", "reels"):
        PF.forget(p)
    config.update(platform_modes={}, publish_targets=None, assist_browser=None)
    yield opened
    _cancel_assist()  # a failed test must not leave a waiting post behind for the next ones
    AA.reset_for_tests()
    config.update(platform_modes={}, publish_targets=None, assist_browser=None)
    PF._assist_cache.update(at=0.0)


def _not_assist_idle() -> bool:
    from sharkyclips.web import app as A

    return not any(j.status in ("queued", "running") and not (j.kind == "post" and j.stage == "assist")
                   for j in A.jobs.jobs())


def _drive_yt(max_ticks: int = 20) -> list[str]:
    """Like _drive, but the assisted posts may keep waiting for the person meanwhile."""
    from sharkyclips.web.publishing import scheduler

    acts: list[str] = []
    for _ in range(max_ticks):
        a = [x for x in scheduler.tick() if not x.startswith(("stats", "hooks"))]
        _wait(_not_assist_idle)
        acts += a
        if not a:
            break
    return acts


def _cancel_assist() -> None:
    from sharkyclips.web import app as A

    for j in A.jobs.jobs():
        if j.status in ("queued", "running") and j.kind == "post":
            A.jobs.cancel(j.id)
    _wait(_idle, 60)


def _share(c, project, platforms, cids=("c01",)) -> dict:
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": list(cids), "platforms": platforms, "undo_s": 0})
    assert r.status_code == 200, r.text
    from sharkyclips.web import share as S

    S.wait_batch(project.id, 30)
    return r.json()


# ===================================================================== one Share press


def test_one_share_press_youtube_uploads_once_tiktok_and_instagram_open_filled_in(yt, browser):  # noqa: F811
    from sharkyclips.web import assist_api as AA

    assert PF.mode("tiktok") == "assist" and PF.mode("reels") == "assist"  # nothing to set up first
    project = _project("pub-oneclick", 2)
    _rendered(project, "c01")
    _ready(project, "c01")
    c = _client()
    plan = c.post(f"/api/share/{project.id}/plan", json={"clips": ["c01"], "platforms": ["youtube", "tiktok", "reels"]}).json()
    assert plan["problems"] == 0 and not plan["needs_consent"] and plan["count"] == 1  # nothing to answer
    _share(c, project, ["youtube", "tiktok", "reels"])
    _drive_yt()
    # YouTube: exactly one upload, while nobody has pressed Post on TikTok / Instagram yet
    assert len(yt.videos) == 1
    vid = next(iter(yt.videos.values()))
    assert vid["snippet"]["title"] and vid["snippet"]["tags"]
    assert (_rec(project, "c01", "tiktok").get("status") or "") != "published"
    # TikTok and Instagram: the upload pages open filled in (one after the other), the person posts
    # (the task exists a moment before its page opens: wait for the page, a slow CI runner asked in between)
    _wait(lambda: "https://www.tiktok.com/tiktokstudio/upload" in browser, 30)
    t = AA.find(project.id, "c01", "tiktok")
    assert t["platform"] == "tiktok" and "#" in (t.get("text") or "")
    # sharing again never uploads twice
    again = c.post(f"/api/publish/{project.id}/c01", json={"platforms": ["youtube"], "when": "now"}).json()
    assert again["results"]["youtube"].get("skipped") or again["results"]["youtube"]["status"] == "published"
    _drive_yt()
    assert len(yt.videos) == 1
    _cancel_assist()


# ===================================================================== YouTube sign-in


def test_youtube_renews_its_sign_in_in_the_background(yt):  # noqa: F811
    youtube._fresh.clear()
    before = yt.refreshes
    assert youtube.keep_fresh() == "refreshed" and yt.refreshes == before + 1
    assert youtube.keep_fresh() is None  # not again within a few hours
    youtube._fresh.clear()
    yt.revoke_refresh = True  # e.g. 7 days passed while the Google app is in "Testing"
    assert youtube.keep_fresh() == "signed_out"
    assert not youtube.connected() and youtube.signed_out()
    simple = _client().get("/api/accounts/simple").json()["youtube"]
    assert simple == {"platform": "youtube", "connected": False, "reconnect": True, "can_connect": True,
                      "account": None, "avatar": False, "connected_at": None}


def _reconnect(fake) -> None:
    url = youtube.auth_url("http://127.0.0.1:8123/")
    import requests

    loc = requests.get(url, allow_redirects=False, timeout=10).headers["Location"]
    q = dict(__import__("urllib.parse").parse.parse_qsl(loc.split("?", 1)[1]))
    youtube.finish_auth(q["code"], q["state"])


def test_signed_out_share_waits_in_the_queue_and_goes_by_itself_after_reconnect(yt):  # noqa: F811
    from sharkyclips.web import multipost as MP

    project = _project("pub-reconnect", 2)
    _ready(project, "c01")
    youtube._fresh.clear()
    yt.revoke_refresh = True
    assert youtube.keep_fresh() == "signed_out"
    c = _client()
    board = c.get(f"/api/share/{project.id}").json()
    assert board["platforms"]["youtube"]["usable"] and board["platforms"]["youtube"]["waits_reconnect"]
    _share(c, project, ["youtube"])
    acts = _drive()
    key = P.key_of(project.id, "c01")
    it = P.get(key)
    assert not it.get("attention") and (it.get("waiting") or {}).get("reason") == "reconnect", (acts, it)
    st = MP.clip_states(project, "c01")["youtube"]
    assert st["status"] == "preparing" and st["wait"]["code"] == "reconnect" and not yt.videos
    # the one-click reconnect: it goes up by itself, exactly once
    yt.revoke_refresh = False
    _reconnect(yt)
    acts = _drive()
    assert any(a.startswith("resumed:") for a in acts), acts
    assert len(yt.videos) == 1
    assert not (P.get(key) or {}).get("waiting")


def test_a_sign_out_during_the_upload_waits_too_and_resumes(yt):  # noqa: F811
    from sharkyclips.web import publishing as WP

    project = _project("pub-reconnect2", 2)
    _ready(project, "c01")
    c = _client()
    _share(c, project, ["youtube"])
    key = P.key_of(project.id, "c01")
    # Google ends the sign-in while the clip is on its way: the upload step fails with signed_out
    yt.revoke_refresh = True
    youtube._expire_access()
    _drive()
    it = P.get(key)
    if yt.videos:  # the upload won the race: nothing left to check
        return
    assert not it.get("attention") and (it.get("waiting") or {}).get("reason") == "reconnect", it
    assert WP.WAIT_TEXT["reconnect"][0].startswith("Waiting for YouTube")
    yt.revoke_refresh = False
    _reconnect(yt)
    _drive()
    assert len(yt.videos) == 1


# ===================================================================== ClipShift' own TikTok / Instagram apps


@pytest.fixture
def platforms_fake(monkeypatch, tmp_path, cfg):  # noqa: F811
    from sharkyclips.web import multipost as MP

    f = FakePlatforms()
    monkeypatch.setenv("SHARKYCLIPS_TIKTOK_ENDPOINT", f.url)
    monkeypatch.setenv("SHARKYCLIPS_IG_ENDPOINT", f.url)
    monkeypatch.setenv("SHARKYCLIPS_FB_ENDPOINT", f.url)
    keys = tmp_path / "official_apps.json"
    keys.write_text(json.dumps({"tiktok": {"client_key": "sc-official-ck", "client_secret": "sc-official-cs"},
                                "reels": {"app_id": "sc-official-ig", "app_secret": "sc-official-igs"}}))
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_APPS", str(keys))
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_RELAY", f"{f.url}/relay/instagram")
    monkeypatch.setattr(MP, "POLL_S", 0.01)
    monkeypatch.setattr(MP.igpace, "MIN_GAP_HOURS", 0.0)
    for p in ("tiktok", "reels"):
        PF.forget(p)
    PF._creator_cache.clear()
    PF._connect_note.clear()
    config.update(platform_modes={}, publish_targets=None, ig_paused_at=1.0)
    _clean_projects()
    yield f
    _wait(_idle, 60)
    f.close()
    for p in ("tiktok", "reels"):
        PF.forget(p)
    PF._creator_cache.clear()
    PF._connect_note.clear()
    config.update(platform_modes={}, publish_targets=None)
    _clean_projects()


def test_switch_off_nothing_talks_to_tiktok_or_instagram(platforms_fake, monkeypatch):
    monkeypatch.delenv("SHARKYCLIPS_OFFICIAL_API", raising=False)
    assert official.SWITCH == {"tiktok": False, "reels": False, "facebook": False}  # until the platforms approve the app
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_APPS", "none.json")  # an installation without the keys
    monkeypatch.setattr(official, "FILE", "no_such_official_apps.json")
    assert not official.enabled("tiktok") and not official.enabled("reels") and not PF.meta_on()
    c = _client()
    simple = c.get("/api/accounts/simple").json()
    for p in ("tiktok", "reels"):
        assert simple[p]["connected"] is False and simple[p]["can_connect"] is False and not simple[p]["note"]
        r = c.post(f"/api/platforms/{p}/official/connect", json={"open": False})
        assert r.status_code == 400
    with pytest.raises(ClipShiftError):
        PF.official_start("reels", 8000)
    assert PF.mode("tiktok") != "api" and PF.mode("reels") != "api"
    assert platforms_fake.state["calls"] == [] or not any("/oauth" in str(x) for x in platforms_fake.state["calls"])


def test_keys_missing_means_off_even_with_the_switch_on(monkeypatch, tmp_path):
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "tiktok,reels")
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_APPS", str(tmp_path / "none.json"))
    monkeypatch.setattr(official, "FILE", "no_such_official_apps.json")
    assert official.switched_on("tiktok") and not official.enabled("tiktok")


def _connect_tiktok(c, fake) -> None:
    r = c.post("/api/platforms/tiktok/official/connect", json={"open": False})
    assert r.status_code == 200, r.text
    q = _q(r.json()["url"])
    assert q["client_key"] == "sc-official-ck" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"].startswith("http://127.0.0.1:") and q["redirect_uri"].endswith("/api/platforms/tiktok/callback")
    fake.state["codes"]["OK1"] = q["code_challenge"]
    page = c.get("/api/platforms/tiktok/callback", params={"code": "OK1", "state": q["state"]})
    assert page.status_code == 200 and "TikTok is connected" in page.text


def test_switch_on_tiktok_connect_post_status_errors_and_refresh(platforms_fake, monkeypatch):
    fake = platforms_fake
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "tiktok")
    fake.state["privacy_options"] = ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]
    c = _client()
    assert c.get("/api/accounts/simple").json()["tiktok"]["can_connect"] is True
    _connect_tiktok(c, fake)
    assert PF.mode("tiktok") == "api"  # no mode to pick: connected = automatic
    simple = c.get("/api/accounts/simple").json()["tiktok"]
    assert simple["connected"] is True and simple["reconnect"] is False
    assert (PF.load_app("tiktok") or {}).get("audited") is True  # approved app: public posts allowed
    project = _project("pub-official-tt", 2)
    _rendered(project, "c01")
    _rendered(project, "c02")
    # a post: upload -> processing -> published (status checks)
    fake.state["tt_processing_polls"] = 2
    r = c.post(f"/api/publish/{project.id}/c01", json={"platforms": ["tiktok"], "when": "now", "consent": True,
                                                      "tiktok": {"privacy": "PUBLIC_TO_EVERYONE"}})
    assert r.status_code == 200, r.text
    _wait(lambda: _rec(project, "c01", "tiktok").get("status") in ("published", "failed"), 60)
    rec = _rec(project, "c01", "tiktok")
    assert rec["status"] == "published", rec
    assert fake.state["status_polls"] >= 2 and len(fake.state["tiktok_posts"]) == 1
    # an expired access token is renewed by itself (refresh) and the post still goes
    refreshes = fake.state["refreshes"]
    fake.state["tt_expire_token"] = True
    fake.state["tt_rate_limit"] = 1  # and one "too many requests": tried again by itself
    c.post(f"/api/publish/{project.id}/c02", json={"platforms": ["tiktok"], "when": "now", "consent": True,
                                                   "tiktok": {"privacy": "PUBLIC_TO_EVERYONE"}})
    from sharkyclips.web import multipost as MP

    _wait(_idle, 30)
    r2 = _rec(project, "c02", "tiktok")
    assert r2["status"] == "failed" and r2["error"]["kind"] == "rate_limit" and r2["next_try_at"]
    PF.record(project, "c02", "tiktok", next_try_at=__import__("time").time() - 1)
    assert any(a.startswith("retry:tiktok") for a in MP.tick())
    _wait(_idle, 30)
    assert _rec(project, "c02", "tiktok")["status"] == "published", _rec(project, "c02", "tiktok")
    assert fake.state["refreshes"] > refreshes
    # a failed processing on TikTok's side: said on the clip, never "published"
    project2 = _project("pub-official-tt2", 2)
    _rendered(project2, "c01")
    fake.state["tt_fail_status"] = "file_format_check_failed"
    c.post(f"/api/publish/{project2.id}/c01", json={"platforms": ["tiktok"], "when": "now", "consent": True,
                                                    "tiktok": {"privacy": "PUBLIC_TO_EVERYONE"}})
    _wait(lambda: _rec(project2, "c01", "tiktok").get("status") in ("published", "failed"), 60)
    assert _rec(project2, "c01", "tiktok")["status"] == "failed"
    # the refresh token died: one-click "Reconnect", and the mode falls back to the filled page
    tok = PF.load_token("tiktok")
    tok.update(refresh_token="REVOKED", expires_at=0)
    PF.save_token("tiktok", tok)
    PF.keep_fresh()
    simple = c.get("/api/accounts/simple").json()["tiktok"]
    assert simple["connected"] is False and simple["reconnect"] is True and PF.mode("tiktok") != "api"
    _connect_tiktok(c, fake)
    assert PF.mode("tiktok") == "api"


def _unified_connect(c, fake, code="AQB"):
    r = c.post("/api/platforms/reels/official/connect", json={"open": False})
    assert r.status_code == 200, r.text
    q = _q(r.json()["url"])
    fake.state["fb_codes"][code] = True
    return r.json()["url"], q, c.get("/api/platforms/reels/callback", params={"code": code, "state": q["state"]})


def test_switch_on_instagram_unified_login_through_the_relay_post_and_disconnect(platforms_fake, monkeypatch):
    from fake_platforms import FB_IG_ID

    fake = platforms_fake
    fake.state["fb_pages"] = "assigned"  # shared in the login: no Facebook Page anywhere
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "reels")
    assert PF.meta_on()
    c = _client()
    # a wrong state is refused (login CSRF)
    c.post("/api/platforms/reels/official/connect", json={"open": False})
    bad = c.get("/api/platforms/reels/callback", params={"code": "AQB", "state": "1.wrong"})
    assert "expired" in bad.text and not PF.connected("reels")
    url, q, page = _unified_connect(c, fake)
    assert "Instagram is connected" in page.text, page.text
    # Meta's login link: the configuration names the permissions, so no scope is sent
    assert url.startswith(f"{fake.url}/dialog/oauth?")
    port, _, nonce = q.pop("state").partition(".")
    assert port.isdigit() and nonce  # the website relay reads the port from the state
    assert q == {"client_id": "sc-official-ig", "config_id": official.REELS_CONFIG, "response_type": "code",
                 "redirect_uri": f"{fake.url}/relay/instagram"}
    tok = PF.load_token("reels")
    assert (tok["graph"], tok["user_id"], tok["official"], tok["expires_at"]) == ("facebook", FB_IG_ID, True, 0)
    simple = c.get("/api/accounts/simple").json()["reels"]
    assert PF.mode("reels") == "api" and simple["connected"] is True and simple["account"] == "@democreator48"
    project = _project("pub-official-ig", 2)
    _rendered(project, "c01")
    fake.state["ig_processing_polls"] = 1
    r = c.post(f"/api/publish/{project.id}/c01", json={"platforms": ["reels"], "when": "now"})
    assert r.status_code == 200, r.text
    _wait(lambda: _rec(project, "c01", "reels").get("status") in ("published", "failed"), 60)
    assert _rec(project, "c01", "reels")["status"] == "published", _rec(project, "c01", "reels")
    assert len(fake.state["ig_posts"]) == 1
    assert ("POST", f"/v27.0/{FB_IG_ID}/media_publish") in fake.state["fb_calls"]
    PF.forget("reels", everything=False)  # Disconnect ends the access at Meta too
    assert fake.state["fb_revokes"] == 1 and not PF.connected("reels")


def test_instagram_unified_login_that_ends_or_goes_wrong(platforms_fake, monkeypatch):
    fake = platforms_fake
    config.update(ui_language="en")  # the error pages speak the UI language: another test may leave one set
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "reels")
    c = _client()
    # Cancel on Meta's page
    page = c.get("/api/platforms/reels/callback", params={"error": "access_denied", "error_description": "Permissions error"})
    assert "access wasn" in page.text and "Connect again" in page.text
    # no professional account shared, then one that may not post: told in plain words, nothing is kept
    fake.state["fb_pages"] = "none"
    page = _unified_connect(c, fake)[2]
    assert "professional account" in page.text and "token" not in page.text and not PF.connected("reels")
    fake.state.update(fb_pages="assigned", fb_no_publish=True)
    page = _unified_connect(c, fake)[2]
    assert "@democreator48" in page.text and not PF.connected("reels")
    # a configuration whose access ends (60 days): after that day the app asks to connect again
    fake.state.update(fb_no_publish=False, fb_expires_in=5184000)
    assert "Instagram is connected" in _unified_connect(c, fake)[2].text
    tok = PF.load_token("reels")
    assert 59 * 86400 < tok["expires_at"] - time.time() < 61 * 86400
    PF.save_token("reels", {**tok, "expires_at": time.time() - 5})
    with pytest.raises(ClipShiftError):
        PF._ig_token()
    assert c.get("/api/accounts/simple").json()["reels"]["reconnect"] is True


def test_the_app_secret_is_never_in_an_error(platforms_fake, monkeypatch):
    """requests puts the whole address (with the secret) into its connection errors."""
    monkeypatch.setenv("SHARKYCLIPS_OFFICIAL_API", "reels")
    c = _client()
    q = _q(c.post("/api/platforms/reels/official/connect", json={"open": False}).json()["url"])
    monkeypatch.setenv("SHARKYCLIPS_FB_ENDPOINT", "http://127.0.0.1:9")
    with pytest.raises(ClipShiftError) as exc:
        PF.ig_finish("AQB", q["state"], require_state=True)
    assert "sc-official-igs" not in f"{exc.value} {exc.value.hint}" and exc.value.__suppress_context__


def test_the_instagram_messages_exist_in_every_language():
    assert set(PF._IG_OFFICIAL) == {"en", "tr", "es", "pt", "de", "fr", "hu", "ru", "ar", "zh", "ja", "pl"}
    assert all("{account}" in t["no_publish"][0] for t in PF._IG_OFFICIAL.values())


def test_the_tiktok_callback_may_be_opened_from_tiktoks_page():
    from sharkyclips.web import security

    assert "/api/platforms/tiktok/callback" in security.NAVIGABLE_API
    assert "/api/platforms/reels/callback" in security.NAVIGABLE_API


def test_platform_numbers_go_after_30_days_and_all_on_disconnect(cfg):  # noqa: F811
    import time

    project = _project("pub-purge", 2)
    PF.record(project, "c01", "tiktok", status="published", url="https://www.tiktok.com/@a/video/1",
              views=10, likes=2, stats_at=time.time())
    PF.record(project, "c02", "tiktok", status="published", url="https://www.tiktok.com/@a/video/2",
              views=5, likes=1, stats_at=time.time() - 31 * 86400)
    assert PF.purge_stats("tiktok") == 1
    recs = PF.records(project)
    assert recs["c01"]["tiktok"]["views"] == 10 and "views" not in recs["c02"]["tiktok"]
    assert recs["c02"]["tiktok"]["url"].endswith("/2")  # the post itself stays known
    PF.forget("tiktok", everything=False)
    assert "views" not in PF.records(project)["c01"]["tiktok"] and PF.records(project)["c01"]["tiktok"]["url"]
    _clean_projects()


def test_the_websites_instagram_relay_page_is_built_with_its_script_pinned():
    import base64
    import hashlib
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    page = (root / "docs" / "site" / "connect" / "instagram.html").read_text(encoding="utf-8")
    script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in page and "default-src 'none'" in page
    assert "/api/platforms/reels/callback" in script and "127.0.0.1" in script
    assert official.RELAY.endswith("/connect/instagram.html")
    privacy = (root / "docs" / "site" / "privacy.html").read_text(encoding="utf-8")
    assert 'id="tiktok"' in privacy and 'id="instagram"' in privacy and "video.publish" in privacy
    assert "instagram_content_publish" in privacy


def test_a_missing_account_picture_is_no_error(yt):  # noqa: F811
    from sharkyclips import platforms as PF

    PF.avatar_path("youtube").unlink(missing_ok=True)
    r = _client().get("/api/accounts/youtube/avatar")  # the fake channel's picture can't be fetched
    assert r.status_code == 204 and not r.content
    PF.avatar_path("youtube").parent.mkdir(parents=True, exist_ok=True)
    PF.avatar_path("youtube").write_bytes(b"picture")
    assert _client().get("/api/accounts/youtube/avatar").content == b"picture"
    PF.avatar_path("youtube").unlink()


def test_profile_picture_survives_one_hanging_answer(monkeypatch):
    """2026-12-19, first real Instagram sign-in: Meta's picture server hung over IPv6; the next try goes over IPv4."""
    from types import SimpleNamespace

    calls = []

    def hangs(url, timeout):
        calls.append("any")
        raise OSError("Read timed out")

    def works(url, timeout):
        calls.append("ipv4")
        return SimpleNamespace(status_code=200, content=b"picture")

    monkeypatch.setattr(PF, "_http", lambda: SimpleNamespace(get=hangs))
    monkeypatch.setattr(PF, "_http_ipv4", lambda: SimpleNamespace(get=works))
    PF.avatar_path("reels").unlink(missing_ok=True)
    try:
        PF.save_avatar("reels", "https://pictures.example/me.jpg")
        assert PF.avatar_path("reels").read_bytes() == b"picture" and calls == ["any", "ipv4"]
        calls.clear()
        for door in ("_http", "_http_ipv4"):
            monkeypatch.setattr(PF, door, lambda: SimpleNamespace(get=lambda url, timeout: calls.append(1) or 1 / 0))
        PF.save_avatar("reels", "https://pictures.example/me.jpg")  # never an error, never endless
        assert len(calls) == 3
    finally:
        PF.avatar_path("reels").unlink(missing_ok=True)

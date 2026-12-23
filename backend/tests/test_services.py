"""1.2.119: the user's own Zernio / Upload-Post key (services.py) against fake servers: what each kind of trouble
is called, that the key stays secret, and that nothing is posted twice."""

from __future__ import annotations

import json
import socket

import pytest

from fake_services import UKEY, ZKEY, FakeServices, account
from sharkyclips import config, redact, services as SV


@pytest.fixture
def fake(monkeypatch):
    f = FakeServices()
    base = f.start()
    monkeypatch.setenv("SHARKYCLIPS_ZERNIO_ENDPOINT", f"{base}/v2")
    monkeypatch.setenv("SHARKYCLIPS_UPLOADPOST_ENDPOINT", base)
    yield f
    for s in SV.SERVICES:
        SV.forget(s)
    f.stop()


def _why(fn, *a, **kw) -> SV.ServiceError:
    with pytest.raises(SV.ServiceError) as e:
        fn(*a, **kw)
    return e.value


def _video(tmp_path, size=300_000):
    f = tmp_path / "v.mp4"
    f.write_bytes(b"\0\0\0\x18ftypmp42" + b"x" * size)
    return f


def test_connect_shows_the_accounts_and_never_the_key(fake):
    v = SV.check("zernio", f'  "Bearer {ZKEY}"\n')  # pasted the way people paste
    assert v["has_key"] and v["platforms"]["reels"]["account"] == "demo.creator"
    assert v["platforms"]["tiktok"]["connected"] and SV.ready("reels") and SV.ready("tiktok") and not SV.ready("facebook")
    assert ZKEY not in json.dumps(v)
    raw = (config.config_dir() / "services" / "zernio" / "key.enc").read_bytes()
    if __import__("sys").platform == "win32":
        assert ZKEY.encode() not in raw
    v = SV.check("uploadpost", UKEY)
    assert v["left"]["left"] == 8 and v["platforms"]["facebook"]["account"] == "Demo Page"
    SV.forget("zernio")
    assert not SV.ready("reels") and not SV.view("zernio")["has_key"]


def test_the_key_is_masked_in_every_log_and_report():
    for line in (f"Authorization: Bearer {ZKEY}", f"key={ZKEY}", f"Authorization: Apikey {UKEY}", f"'Apikey {UKEY}'"):
        out = redact.redact(line)
        assert ZKEY not in out and UKEY not in out, out
    e = SV.ServiceError("refused", f"it said {ZKEY}")
    assert ZKEY not in str(e) and ZKEY not in (e.detail or "")


@pytest.mark.parametrize("key", ["", "two words", "sk_wrong", "ключ"])
def test_a_bad_key_is_not_kept(fake, key):
    assert _why(SV.check, "zernio", key).code == "bad_key"
    assert not SV.view("zernio")["has_key"]


def test_a_bad_new_key_keeps_the_old_one(fake):
    SV.check("zernio", ZKEY)
    assert _why(SV.check, "zernio", "sk_other").code == "bad_key"
    assert SV.ready("reels")


def test_a_read_only_key_is_said_at_once(fake):
    fake.state["read_only"] = True
    assert _why(SV.check, "zernio", ZKEY).code == "bad_key"


def test_service_down_and_no_network(fake, monkeypatch):
    fake.state["z_down"] = True
    e = _why(SV.check, "zernio", ZKEY)
    assert e.code == "down" and e.transient
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("SHARKYCLIPS_ZERNIO_ENDPOINT", f"http://127.0.0.1:{port}/v2")
    e = _why(SV.check, "zernio", ZKEY)
    assert e.code in ("down", "offline") and e.sure
    import requests

    monkeypatch.setattr(requests, "request", lambda *a, **k: (_ for _ in ()).throw(
        requests.ConnectionError("NameResolutionError: getaddrinfo failed")))
    assert _why(SV.check, "zernio", ZKEY).code == "offline"


def test_accounts_signed_out_or_missing(fake):
    fake.state["accounts"] = [account("instagram", "ig1", "demo", needsReconnection=True, status="disconnected")]
    v = SV.check("zernio", ZKEY)
    assert v["platforms"]["reels"]["why"] == "reconnect" and v["platforms"]["tiktok"]["why"] == "no_account"
    assert not SV.ready("reels") and not SV.ready("tiktok")
    fake.state["fb_pages"] = []
    assert SV.check("uploadpost", UKEY)["platforms"]["facebook"]["why"] == "no_page"


def test_two_accounts_the_user_picks(fake):
    fake.state["accounts"].append(account("instagram", "ig2", "second"))
    assert len(SV.check("zernio", ZKEY)["platforms"]["reels"]["choices"]) == 2
    SV.pick("zernio", "reels", "ig2")
    assert SV.account("reels")["id"] == "ig2"
    assert SV.check("zernio")["platforms"]["reels"]["account"] == "second"  # a new check keeps the choice


def test_a_broken_upload_starts_again_and_never_carries_the_key(fake, tmp_path):
    SV.check("zernio", ZKEY)
    fake.state["cut_puts"] = 1
    seen: list[float] = []
    url = SV.z_upload(_video(tmp_path, 3_000_000), "video/mp4", seen.append, wait=lambda s: None)
    assert url.startswith("https://media.zernio.com/") and fake.state["puts"] == 1 and seen[-1] == 1.0
    assert set(fake.state["put_auth"]) == {None}
    fake.state["cut_puts"] = 9
    assert _why(SV.z_upload, _video(tmp_path), "video/mp4", wait=lambda s: None).code == "upload"


def test_a_lost_answer_never_makes_a_second_post(fake):
    SV.check("zernio", ZKEY)
    fake.state["lose_answers"] = 1
    args = ("reels", "ig1", "text #a", "https://media.zernio.com/temp/up1", {}, "same-key")
    e = _why(SV.z_post, *args)
    assert not e.sure and e.transient  # nobody knows: never the helped way now
    assert SV.z_post(*args) == "post1" and len(fake.state["posts"]) == 1
    assert SV.z_post(*args[:-1], "another-key") == "post1"  # Zernio knows this content already
    st = SV.z_state("post1", "reels")
    assert st["state"] == "out" and st["url"] == "https://www.instagram.com/p/post1/"


@pytest.mark.parametrize(("text", "code"), [
    ("Instagram requires a Business or Creator account. Personal accounts are not supported.", "personal"),
    ("Posting limit for this account was reached.", "limit"),
    ("The access token has expired. Please reconnect.", "reconnect"),
    ("Instagram blocked publishing: spam", "check_first"),
    ("The video is broken", "refused")])
def test_what_a_platforms_no_means(fake, text, code):
    SV.check("zernio", ZKEY)
    fake.state["leg_error"] = text
    SV.z_post("reels", "ig1", "t", "https://media.zernio.com/temp/up1", {}, "k")
    st = SV.z_state("post1", "reels")
    assert (st["state"], st["code"]) == ("failed", code)


@pytest.mark.parametrize(("http", "code", "want"), [(402, "payment_required", "payment"), (429, "rate_limited", "limit"),
                                                    (409, "account_reconnect_required", "reconnect"),
                                                    (403, "account_not_enabled_for_posting", "no_account")])
def test_a_refused_post_is_certain(fake, http, code, want):
    SV.check("zernio", ZKEY)
    fake.state["post_errors"] = [(http, code, "No.", None)]
    e = _why(SV.z_post, "reels", "ig1", "t", "https://media.zernio.com/temp/up1", {}, "k")
    assert e.code == want and e.sure


def test_tiktoks_daily_limit_waits_at_zernio_and_is_taken_back(fake):
    SV.check("zernio", ZKEY)
    fake.state["deferral"] = True
    opt = SV.z_options("tiktok", cover_url=None, cover_ms=1200, ai=True, settings={"privacy": "SELF_ONLY"},
                       rules=SV.z_rules("tiktok", "tt1"), consent=True)
    assert opt["privacyLevel"] == "PUBLIC_TO_EVERYONE" and opt["videoMadeWithAi"] and opt["videoCoverTimestampMs"] == 1200
    SV.z_post("tiktok", "tt1", "t", "https://media.zernio.com/temp/up1", opt, "k")
    assert SV.z_state("post1", "tiktok") == {"state": "held", "url": None, "code": "limit", "detail": None}
    assert SV.z_take_back("post1") and not fake.state["posts"]


def test_tiktok_without_the_consent_is_refused(fake):
    SV.check("zernio", ZKEY)
    opt = SV.z_options("tiktok", cover_url=None, cover_ms=None, ai=False, settings=None, rules=None, consent=False)
    assert _why(SV.z_post, "tiktok", "tt1", "t", "https://x/y", opt, "k").code == "refused"


def test_facebook_one_request_with_cover_and_text(fake, tmp_path):
    SV.check("uploadpost", UKEY)
    cover = tmp_path / "c.jpg"
    cover.write_bytes(b"\xff\xd8jpg")
    acc = SV.account("facebook")["id"]
    assert acc == "demo|900"
    fake.state["fb_lose"] = 1
    f = _video(tmp_path)
    assert not _why(SV.u_post, acc, f, "Merhaba #örgü", cover, True, "rid1").sure
    SV.u_post(acc, f, "Merhaba #örgü", cover, True, "rid1")
    up = fake.state["fb_uploads"]["rid1"]
    assert up["video"] == f.stat().st_size and up["description"] == "Merhaba #örgü" and up["facebook_thumbnail"] == 5
    assert up["facebook_page_id"] == "900" and len(fake.state["fb_uploads"]) == 1
    assert SV.u_state("rid1")["url"] == "https://www.facebook.com/reel/77" and SV.u_state("nope")["state"] == "missing"


def test_facebooks_ten_a_month(fake, tmp_path):
    SV.check("uploadpost", UKEY)
    fake.state["fb_used"] = 10
    e = _why(SV.u_post, "demo|900", _video(tmp_path), "t", None, False, "r")
    assert e.code == "limit" and e.sure


def test_a_found_problem_turns_the_way_off_until_the_next_check(fake):
    SV.check("zernio", ZKEY)
    SV.note_problem("reels", "personal")
    assert not SV.ready("reels") and SV.ready("tiktok") and SV.view("zernio")["platforms"]["reels"]["why"] == "personal"
    SV.note_problem("reels", "bad_key")
    assert not SV.ready("tiktok")
    SV.check("zernio")
    assert SV.ready("reels") and SV.ready("tiktok")


def test_the_test_address_is_only_for_this_computer(monkeypatch):
    monkeypatch.setenv("SHARKYCLIPS_ZERNIO_ENDPOINT", "https://evil.example/v2")
    with pytest.raises(Exception, match="this computer"):
        SV.check("zernio", ZKEY)


def test_a_slow_check_never_brings_a_key_back(fake, monkeypatch):
    """1.2.119: Disconnect (or a new key) while the check of every few hours is still asking the service."""
    SV.check("zernio", ZKEY)
    real = SV._z_accounts

    def slow(key):
        out = real(key)
        SV.forget("zernio")
        return out

    monkeypatch.setattr(SV, "_z_accounts", slow)
    SV.check("zernio")
    assert not SV.load("zernio") and not SV.view("zernio")["has_key"]


def test_a_pick_during_a_slow_check_or_a_noted_problem_is_kept(fake, monkeypatch):
    """1.2.121: "Try the connection" and a post's noted problem wrote back a copy read before, so a pick made
    meanwhile (another window, the keep-fresh thread) was lost."""
    fake.state["accounts"].append(account("instagram", "ig2", "second"))
    fake.state["accounts"].append(account("tiktok", "tt1", "tok"))
    SV.check("zernio", ZKEY)
    real = SV._z_accounts

    def slow(k):  # the user picks while the check waits for the service
        out = real(k)
        SV.pick("zernio", "reels", "ig2")
        return out

    monkeypatch.setattr(SV, "_z_accounts", slow)
    SV.check("zernio")
    assert SV.account("reels")["id"] == "ig2"
    monkeypatch.setattr(SV, "_z_accounts", real)
    SV.pick("zernio", "reels", "ig1") if any(a["id"] == "ig1" for a in SV.load("zernio")["accounts"]["reels"]) else None
    before = SV.account("reels")["id"]
    real_account = SV.account

    once = []

    def account_then_pick(platform):  # a pick lands between note_problem's read and its write
        a = real_account(platform)
        if platform == "tiktok" and not once:
            once.append(1)
            SV.pick("zernio", "reels", "ig2" if before != "ig2" else "ig1")
        return a

    monkeypatch.setattr(SV, "account", account_then_pick)
    SV.note_problem("tiktok", "reconnect")
    monkeypatch.setattr(SV, "account", real_account)
    d = SV.load("zernio")
    assert d["picked"]["reels"] != before, "the pick made meanwhile is kept"
    assert [r for r in d["accounts"]["tiktok"] if r["id"] == "tt1"][0]["ok"] is False

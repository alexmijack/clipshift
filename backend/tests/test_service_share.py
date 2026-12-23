"""1.2.119 "Share everywhere" through the user's own Zernio / Upload-Post key, end to end against fake servers:

* Instagram, TikTok and Facebook go by themselves with cover, text and hashtags; YouTube never waits for them
* what the service can't do goes the helped way by itself, with the reason; the others carry on
* a lost answer, a restart, a cancel: the same clip is never posted twice
"""

from __future__ import annotations

import time

import pytest

import shortfile
from fake_services import UKEY, ZKEY, FakeServices, account
from sharkyclips import config, platforms as PF, services as SV, shortsfmt
from test_multipost import _client, _rec, _rendered, _tick
from test_publishing import _idle, _project, _ready, _wait, cfg, yt  # noqa: F401
from test_share_everywhere import _done, _everywhere, helped  # noqa: F401

SOCIAL = ("reels", "facebook", "tiktok")


@pytest.fixture
def fake(monkeypatch, tmp_path, cfg):  # noqa: F811
    from sharkyclips.web import servicepost as SP

    f = FakeServices()
    base = f.start()
    monkeypatch.setenv("SHARKYCLIPS_ZERNIO_ENDPOINT", f"{base}/v2")
    monkeypatch.setenv("SHARKYCLIPS_UPLOADPOST_ENDPOINT", base)
    monkeypatch.setenv("SHARKYCLIPS_DOWNLOADS", str(tmp_path / "dl"))
    monkeypatch.setattr(SP, "POLL_S", 0.02)
    monkeypatch.setattr(SP, "LINK_WAIT_S", 0.05)
    for p in SOCIAL:
        PF.forget(p)
    config.update(platform_modes={})
    SV.check("zernio", ZKEY)
    SV.check("uploadpost", UKEY)
    yield f
    for s in SV.SERVICES:
        SV.forget(s)
    f.stop()


def _one(c, project, platforms, consent=True, **more):
    from sharkyclips.web import share as S

    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": platforms, "undo_s": 0,
                                                         "consent": consent, **more})
    assert r.status_code == 200, r.text
    S.wait_batch(project.id, 60)
    _wait(_idle, 60)
    return {p: _rec(project, "c01", p) for p in SOCIAL}


def _clip(name: str):
    project = _project(name, 2)
    _rendered(project, "c01")
    return project


def test_share_everywhere_posts_by_itself_on_every_platform(yt, fake):  # noqa: F811
    project = _project("pub-svc-all", 2)
    _rendered(project, "c01")
    _ready(project, "c01")
    c = _client()
    plan = c.post(f"/api/share/{project.id}/plan", json={"clips": ["c01"], "platforms": [], "everywhere": True}).json()
    assert plan["tiktok_line"] and not plan["needs_consent"]
    assert plan["platforms"]["reels"]["service"] == "Zernio" and plan["platforms"]["facebook"]["service"] == "Upload-Post"
    from sharkyclips.web import share as S

    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": [], "everywhere": True, "undo_s": 0,
                                                         "consent": True})
    assert r.status_code == 200, r.text
    S.wait_batch(project.id, 60)
    recs = _done(project)
    assert {p: r["status"] for p, r in recs.items()} == dict.fromkeys(SOCIAL, "published")
    assert recs["reels"]["url"] == "https://www.instagram.com/p/post1/" or recs["reels"]["url"].startswith("https://www.instagram.com/p/")
    assert recs["facebook"]["url"] == "https://www.facebook.com/reel/77"
    by = {b["platforms"][0]["platform"]: b for b in fake.state["bodies"]}
    for plat, b in by.items():
        rec = recs["reels" if plat == "instagram" else "tiktok"]
        assert b["content"] == rec["caption"] and "#" in b["content"] and b["publishNow"] is True
        opt = b["platforms"][0]["platformOptions"]
        assert opt.get("thumbnailUrl") or opt.get("thumbOffset") is not None or opt.get("videoCoverTimestampMs") is not None
    assert by["tiktok"]["platforms"][0]["platformOptions"]["expressConsentGiven"] is True
    up = next(iter(fake.state["fb_uploads"].values()))
    assert up["description"] == recs["facebook"]["caption"]
    # pressing again sends nothing a second time
    n = len(fake.state["posts"])
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": [], "everywhere": True, "consent": True})
    assert r.status_code == 400 and len(fake.state["posts"]) == n
    assert ZKEY not in (project.dir / "platform_uploads.json").read_text(encoding="utf-8")


def test_tiktok_without_the_line_about_its_rules_goes_the_helped_way(fake):
    project = _clip("pub-svc-consent")
    recs = _one(_client(), project, ["reels", "tiktok"], consent=False)
    assert recs["reels"]["status"] == "published" and recs["tiktok"]["status"] == "ready"
    assert recs["tiktok"]["mode"] == "semi" and len(fake.state["posts"]) == 1


@pytest.mark.parametrize(("knob", "value", "code"), [
    ("z_down", True, "down"), ("cut_puts", 99, "upload"), ("zkey", "sk_changed", "bad_key"),
    ("leg_error", "Instagram requires a Business account. Personal accounts are not supported.", "personal"),
    ("post_errors", [(402, "payment_required", "Pay.", None)], "payment")])
def test_trouble_falls_back_to_the_helped_way_with_the_reason(fake, monkeypatch, knob, value, code):
    from sharkyclips.web import multipost as MP

    monkeypatch.setattr(MP, "_wait", lambda job, s: time.sleep(min(s, 0.02)))
    project = _clip(f"pub-svc-{code}")
    fake.state[knob] = value
    recs = _one(_client(), project, ["reels", "facebook"])
    r = recs["reels"]
    assert (r["status"], r["mode"], r["service_note"]["code"]) == ("ready", "semi", code), r
    assert recs["facebook"]["status"] == "published"  # the others carry on
    st = _client().get(f"/api/share/{project.id}").json()
    post = next(x for x in st["clips"] if x["id"] == "c01")["posts"]["reels"]
    assert post["service_note"] == r["service_note"]


def test_no_free_upload_left_is_known_before_the_upload(fake):
    project = _clip("pub-svc-quota")
    fake.state["fb_used"] = 10
    r = _one(_client(), project, ["facebook"])["facebook"]
    assert r["status"] == "ready" and r["service_note"]["code"] == "limit" and "POST /api/upload" not in fake.state["calls"]


def test_tiktoks_daily_limit_is_taken_back_before_the_helped_way(fake):
    project = _clip("pub-svc-cap")
    fake.state["deferral"] = True
    r = _one(_client(), project, ["tiktok"])["tiktok"]
    assert r["status"] == "ready" and r["service_note"]["code"] == "limit" and fake.state["deleted"] == ["post1"]


def test_a_lost_answer_is_one_post(fake):
    project = _clip("pub-svc-lost")
    fake.state["lose_answers"] = 1
    fake.state["fb_lose"] = 1
    recs = _one(_client(), project, ["reels", "facebook"])
    assert recs["reels"]["status"] == recs["facebook"]["status"] == "published"
    assert len(fake.state["posts"]) == 1 and len(fake.state["fb_uploads"]) == 1


def test_a_restart_goes_on_where_it_was(fake, monkeypatch):
    """The app stops right after the upload, then right after the post: no second upload, no second post."""
    from sharkyclips.web import servicepost as SP

    project = _clip("pub-svc-restart")
    real = SV.z_post

    def dies(*a, **k):
        real(*a, **k)  # it arrives, then the computer goes off
        raise KeyboardInterrupt

    c = _client()
    monkeypatch.setattr(SV, "z_post", dies)
    PF.record(project, "c01", "reels", mode="service", status="preparing", caption="Hi #x", cover_ms=100)
    from sharkyclips.web import multipost as MP

    with pytest.raises(KeyboardInterrupt):
        MP.run_post(project.id, "c01", "reels")
    rec = _rec(project, "c01", "reels")
    assert rec["service"]["sent"] and rec["service"]["video"]["url"] and not rec["service"].get("post")
    puts = fake.state["puts"]
    monkeypatch.setattr(SV, "z_post", real)
    assert any(a.startswith("resume:reels") for a in _tick())  # the next start
    assert _rec(project, "c01", "reels")["status"] == "published"
    assert fake.state["puts"] == puts and len(fake.state["posts"]) == 1
    assert SP.in_flight(_rec(project, "c01", "reels")) is False
    # the same, but the user cancelled it and presses Share once more: still the same post
    s = _rec(project, "c01", "reels")["service"]
    PF.record(project, "c01", "reels", status="cancelled", service={**s, "sent": time.time()})
    from sharkyclips import history

    history.forget_post(project.id, "c01", "reels")
    _one(c, project, ["reels"])
    assert _rec(project, "c01", "reels")["status"] == "published" and len(fake.state["posts"]) == 1


def test_no_answer_stays_processing_and_the_loop_finds_it_later(fake, monkeypatch):
    from sharkyclips.web import servicepost as SP

    project = _clip("pub-svc-later")
    monkeypatch.setattr(SP, "WAIT_S", 0.0)
    fake.state["polls"] = 1
    r = _one(_client(), project, ["reels"])["reels"]
    assert r["status"] == "processing" and r["mode"] == "service"  # never by hand while nobody knows
    PF.record(project, "c01", "reels", checked_at=0)
    assert any(a.startswith("check:reels") for a in _tick())
    assert _rec(project, "c01", "reels")["status"] == "published" and len(fake.state["posts"]) == 1
    # an answer that never comes: the user is asked to look, nothing is posted again by itself
    PF.record(project, "c01", "reels", status="processing", checked_at=0,
              service={"name": "zernio", "sent": time.time() - 30 * 3600, "post": "gone"})
    _tick()
    r = _rec(project, "c01", "reels")
    assert r["status"] == "failed" and r["error"]["code"] == "check_first" and len(fake.state["posts"]) == 1


def test_tiktoks_address_comes_later(fake):
    project = _clip("pub-svc-link")
    fake.state["keep_url_null"] = True
    r = _one(_client(), project, ["tiktok"])["tiktok"]
    assert r["status"] == "published" and r["url"] == "https://www.tiktok.com/@demo.tok"
    fake.state["keep_url_null"] = False
    PF.record(project, "c01", "tiktok", checked_at=0)
    assert any(a.startswith("link:tiktok") for a in _tick())
    assert _rec(project, "c01", "tiktok")["url"] == "https://www.tiktok.com/p/post1/"


def test_a_signed_out_account_is_noticed_once(fake):
    project = _clip("pub-svc-out")
    fake.state["accounts"][0].update(needsReconnection=True, status="disconnected")
    fake.state["post_errors"] = [(409, "account_reconnect_required", "Reconnect.", None)]
    r = _one(_client(), project, ["reels"])["reels"]
    assert r["status"] == "ready" and r["service_note"]["code"] == "reconnect"
    v = _client().get("/api/services").json()["zernio"]["platforms"]["reels"]
    assert not v["connected"] and v["why"] == "reconnect" and PF.mode("reels") == "semi"


def test_the_order_official_then_the_key_then_the_helped_way(fake, monkeypatch):
    assert PF.mode("reels") == PF.mode("tiktok") == PF.mode("facebook") == "service"
    monkeypatch.setattr(PF, "official_connected", lambda n: n == "tiktok")  # our TikTok app gets approved one day
    assert PF.mode("tiktok") == "api" and PF.mode("reels") == "service"
    monkeypatch.undo()
    SV.forget("zernio")
    assert PF.mode("reels") in ("semi", "assist")


def test_a_big_video_is_made_smaller_before_it_is_sent(fake, monkeypatch, tmp_path):
    project = _clip("pub-svc-big")
    src = project.dir / "clips" / "c01.mp4"
    import subprocess

    from sharkyclips.errors import require_tool
    from sharkyclips.procs import no_window

    subprocess.run([require_tool("ffmpeg", "ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i",
                    "nullsrc=s=1080x1920:r=30:d=4,geq=random(1)*255:128:128", "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264",
                    "-preset", "ultrafast", "-b:v", "40M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                   check=True, **no_window())
    assert src.stat().st_size > 5_000_000
    monkeypatch.setitem(SV.MAX_BYTES, "reels", 5_000_000)
    assert _one(_client(), project, ["reels"])["reels"]["status"] == "published"
    sent = next(u for u in fake.state["uploads"].values() if u["type"] == "video/mp4")
    assert sent["size"] <= 5_000_000 and src.stat().st_size > 5_000_000  # the clip itself stays as it was
    assert shortsfmt.check(next((project.cache_dir / "shortsfix").glob("*small*.mp4")), "reels")["ok"]
    assert shortsfmt.shrink(src, 1_000_000, tmp_path) is None  # would look bad: the helped way keeps the full quality


def test_a_planned_post_goes_out_at_its_time(fake):
    from datetime import datetime, timedelta, timezone

    project = _clip("pub-svc-plan")
    at = datetime.now(timezone.utc) + timedelta(hours=2)
    r = _one(_client(), project, ["reels"], when=at.isoformat())["reels"]
    if r["status"] != "scheduled":  # the share sheet's own field for a picked time
        from sharkyclips.web import multipost as MP

        PF.record(project, "c01", "reels", status="cancelled", service={})
        MP.start(project, "c01", {"platforms": ["reels"], "when": at.isoformat(), "remember": False})
        r = _rec(project, "c01", "reels")
    assert r["status"] == "scheduled" and r["mode"] == "service"
    _tick(at + timedelta(minutes=1))
    assert _rec(project, "c01", "reels")["status"] == "published"


def test_the_page_never_gets_the_key(fake):
    c = _client()
    r = c.post("/api/services/zernio/check", json={"key": "sk_wrong"})
    assert r.status_code == 400 and r.json()["code"] == "bad_key" and "sk_wrong" not in r.text
    for path in ("/api/services", "/api/accounts", "/api/accounts/simple"):
        t = c.get(path).text
        assert ZKEY not in t and UKEY not in t
    fake.state["accounts"].append(account("instagram", "ig2", "second"))
    c.post("/api/services/zernio/check")
    assert c.post("/api/services/zernio/pick", json={"platform": "reels", "account": "ig2"}).json()["platforms"]["reels"]["id"] == "ig2"
    assert c.delete("/api/services/zernio").json()["has_key"] is False
    assert shortfile is not None


def test_two_posts_of_one_clip_share_one_export(tmp_path):
    """Instagram and Facebook take the same file: made once, also when both ask at the same time."""
    import threading
    import time as clock

    from sharkyclips.web import multipost as M

    f, made, got = tmp_path / "x.mp4", [], []

    def make():
        made.append(1)
        clock.sleep(0.3)
        f.write_bytes(b"video")
        return f

    key = ("p", "c", "instagram_reels")
    ts = [threading.Thread(target=lambda: got.append(M._one_export(key, "a", None, make))) for _ in range(3)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert got == [f] * 3 and len(made) == 1
    M._one_export(key, "another cut", None, make)  # the clip was changed in between
    assert len(made) == 2
    f.write_bytes(b"somebody replaced it")
    M._one_export(key, "another cut", None, make)
    assert len(made) == 3

    def broken():
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        M._one_export(key, "third", None, broken)
    assert M._one_export(key, "third", None, make) == f  # a failure holds up nobody


def test_after_a_day_a_lost_answer_is_never_sent_again(fake):
    """1.2.119: the service forgets the number of a post after 24 hours; a PC that was off for two days must not post twice."""
    project = _clip("pub-svc-old")
    for p in ("reels", "facebook"):
        PF.record(project, "c01", p, mode="service", status="processing", caption="Hi #x", checked_at=0,
                  service={"name": SV.OF[p], "sent": time.time() - 30 * 3600, "idem": "n1", "account": "ig1", "text": "Hi #x",
                           "options": {}, "video": {"url": "https://media.zernio.com/temp/up1"}})
    _tick()
    for p in ("reels", "facebook"):
        r = _rec(project, "c01", p)
        assert r["status"] == "failed" and r["error"]["code"] == "check_first"
    assert not fake.state["posts"] and not fake.state["fb_uploads"]
    # "Retry all" and Share leave it alone: only its own Retry, after looking, posts it again
    c = _client()
    assert c.post(f"/api/share/{project.id}/retry", json={"clips": ["c01"]}).json()["done"] == []
    _one(c, project, ["reels"])
    assert not fake.state["posts"] and _rec(project, "c01", "reels")["status"] == "failed"
    c.post(f"/api/publish/{project.id}/c01/retry/reels")
    _done(project)
    assert len(fake.state["posts"]) == 1 and _rec(project, "c01", "reels")["status"] == "published"


def test_a_sent_post_is_followed_whatever_the_clip_is_doing(fake, monkeypatch):
    from sharkyclips.web import multipost as MP, servicepost as SP

    project = _clip("pub-svc-edit")
    monkeypatch.setattr(SP, "WAIT_S", 0.0)
    fake.state["polls"] = 1
    assert _one(_client(), project, ["reels"])["reels"]["status"] == "processing"
    monkeypatch.setattr(MP, "_file_for", lambda *a, **k: pytest.fail("the video is not needed any more"))
    PF.record(project, "c01", "reels", checked_at=0)
    _tick()
    assert _rec(project, "c01", "reels")["status"] == "published"


def test_too_late_to_cancel_is_never_called_cancelled(fake, monkeypatch):
    from sharkyclips.web import multipost as MP, servicepost as SP
    from sharkyclips.web.jobs import JobCancelled

    project = _clip("pub-svc-cancel")
    PF.record(project, "c01", "reels", mode="service", status="preparing", caption="Hi #x")
    monkeypatch.setattr(SV, "z_take_back", lambda post: False)
    monkeypatch.setattr(SV, "z_state", lambda *a: (_ for _ in ()).throw(JobCancelled()))
    with pytest.raises(JobCancelled):
        MP.run_post(project.id, "c01", "reels")
    r = _rec(project, "c01", "reels")
    assert r["status"] == "failed" and r["error"]["code"] == "check_first" and SP.in_flight(r)


@pytest.mark.parametrize("privacy,goes", [("SELF_ONLY", False), ("MUTUAL_FOLLOW_FRIENDS", False),
                                          ("PUBLIC_TO_EVERYONE", True), (None, False)])
def test_a_private_tiktok_never_falls_back_to_the_public_only_key(monkeypatch, privacy, goes):
    """1.2.121: TikTok's own connection signed out -> the own key took over, but Zernio's TikTok connections
    post for everyone only: an "only me" post went out public without the "everybody can see it" line."""
    from sharkyclips.web import multipost as MP

    rec = {"consent_at": time.time(), "settings": {"privacy": privacy} if privacy else {}}
    monkeypatch.setattr(MP, "_rec", lambda p, c, pf: rec)
    monkeypatch.setattr(SV, "ready", lambda pf: True)
    exc = PF.PlatformError("Signed out.", None, "tiktok", "auth", "auth", None)
    assert MP._service_instead(None, "c01", "tiktok", exc) is goes


def test_a_cancel_while_the_post_is_on_its_way_never_deletes_it(fake, monkeypatch):
    """1.2.121: a cancel during the follow step deleted the post at Zernio even while it was being published,
    then the clip was "cancelled" and a new Share could post it a second time. Only a post that waits for
    tomorrow ("held") is taken back."""
    from sharkyclips.web import multipost as MP, servicepost as SP
    from sharkyclips.web.jobs import JobCancelled

    project = _clip("pub-svc-cancel2")
    PF.record(project, "c01", "reels", mode="service", status="preparing", caption="Hi #x")
    taken: list[str] = []
    monkeypatch.setattr(SV, "z_take_back", lambda post: taken.append(post) or True)
    asked = {"n": 0}

    def state(*a):
        asked["n"] += 1
        if asked["n"] == 1:
            raise JobCancelled()
        return {"state": "working", "url": None, "code": None, "detail": None}

    monkeypatch.setattr(SV, "z_state", state)
    with pytest.raises(JobCancelled):
        MP.run_post(project.id, "c01", "reels")
    assert not taken, "never deleted while it may be on its way"
    assert SP.in_flight(_rec(project, "c01", "reels"))


def test_a_clear_no_after_a_lost_answer_never_goes_the_helped_way(fake, monkeypatch):
    """1.2.121: the first send's answer was lost (it may be out), the next try got a clear "no": the clip went the
    helped way, a possible second post. Now the user looks at the account first."""
    from sharkyclips.web import multipost as MP

    project = _clip("pub-svc-lostno")
    PF.record(project, "c01", "reels", mode="service", status="preparing", caption="Hi #x")
    answers = [SV.ServiceError("down", "timeout", sure=False, transient=True),
               SV.ServiceError("refused", "400 duplicate", sure=True)]

    def post(*a, **k):
        raise answers.pop(0) if len(answers) > 1 else answers[0]

    monkeypatch.setattr(SV, "z_post", post)
    monkeypatch.setattr(MP, "_wait", lambda job, s: None)
    MP.run_post(project.id, "c01", "reels")
    r = _rec(project, "c01", "reels")
    assert r["status"] == "failed" and r["error"]["code"] == "check_first", r

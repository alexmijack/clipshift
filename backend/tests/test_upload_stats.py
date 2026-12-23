"""1.2.75 Uploads stats + honest YouTube quota (polish-1: no owner view, no shared-pool counter)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sharkyclips import config, history, uploadstats, youtube

ROOT = Path(__file__).resolve().parents[2]
UTC = timezone.utc
SHARED_ID = "123-shared.apps.googleusercontent.com"
OWN_ID = "456-own.apps.googleusercontent.com"


def _client():
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    return TestClient(app)


@pytest.fixture
def posts():
    """A clean upload history; restores what was there."""
    old = history.load()
    data = {**old, "posts": []}
    history._save(data)

    def add(at: datetime, platform: str, *, manual: bool = False, private: bool = False, n: int = 0) -> None:
        d = history.load()
        d["posts"].append({"key": f"p:{platform}:{n}:{at.isoformat()}", "at": at.isoformat(timespec="seconds"),
                           "project_id": "p", "project_title": "Stream", "clip_id": f"c{n:02d}",
                           "title": f"Clip {n}", "game": "Delta Force", "platform": platform,
                           "url": f"https://example.com/{platform}/{n}", "manual": manual, "private": private})
        history._save(d)

    yield add
    history._save(old)


@pytest.fixture
def quota_files(monkeypatch, tmp_path):
    """No own client, no shared client, no quota file; restored afterwards."""
    for name in ("quota.json", "client.json"):
        (youtube.folder() / name).unlink(missing_ok=True)
    monkeypatch.setenv("SHARKYCLIPS_SHARED_CLIENT", str(tmp_path / "none.json"))
    config.update(youtube_daily_uploads=None)
    yield tmp_path
    for name in ("quota.json", "client.json"):
        (youtube.folder() / name).unlink(missing_ok=True)


def _shared(monkeypatch, tmp_path) -> None:
    f = tmp_path / "google_client.json"
    f.write_text(json.dumps({"client_id": SHARED_ID, "client_secret": "GOCSPX-x", "project_id": "sharky-shared"}),
                 encoding="utf-8")
    monkeypatch.setenv("SHARKYCLIPS_SHARED_CLIENT", str(f))


def _own() -> None:
    youtube.set_client({"installed": {"client_id": OWN_ID, "client_secret": "GOCSPX-own", "project_id": "my-own"}})


# ===================================================================== stats


def test_stats_today_week_total_per_platform(posts):
    tz = timezone(timedelta(hours=1))  # Hungary in winter
    now = datetime(2026, 11, 27, 15, 0, tzinfo=tz)  # a Friday
    posts(now - timedelta(hours=1), "youtube", n=1)
    posts(now - timedelta(hours=2), "tiktok", n=2)
    posts(now - timedelta(hours=3), "reels", manual=True, n=3)  # by hand on Instagram: counts as "manual"
    posts(now - timedelta(days=2), "youtube", private=True, n=4)  # Wednesday: this week
    posts(now - timedelta(days=6), "reels", n=5)  # last Saturday: not this week
    posts(datetime(2026, 11, 26, 23, 30, tzinfo=UTC), "youtube", n=6)  # 00:30 Friday in Hungary: today
    s = uploadstats.stats(now, tz)
    assert s["groups"] == ["youtube", "reels", "tiktok", "facebook", "manual"]
    assert s["today"]["total"] == 4 and s["today"]["by"] == {"youtube": 2, "reels": 0, "tiktok": 1, "facebook": 0,
                                                              "manual": 1}
    assert s["week"]["from"] == "2026-11-23" and s["week"]["total"] == 5
    assert s["total"]["total"] == 6 and sum(s["total"]["by"].values()) == 6
    assert len(s["days"]) == uploadstats.DAYS and s["days"][-1]["date"] == "2026-11-27"
    assert s["days"][-1]["total"] == 4 and s["days"][-3]["by"]["youtube"] == 1
    item = next(i for i in s["today"]["items"] if i["group"] == "manual")
    assert item["platform"] == "reels" and item["status"] == "by_hand" and item["url"].startswith("https://")
    assert item["title"] == "Clip 3" and item["project_title"] == "Stream" and item["at"].endswith("+01:00")
    wed = next(i for i in s["week"]["items"] if i["title"] == "Clip 4")
    assert wed["status"] == "private"
    assert [i["at"] for i in s["today"]["items"]] == sorted((i["at"] for i in s["today"]["items"]), reverse=True)


def test_stats_api_and_empty_history(posts):
    r = _client().get("/api/uploads/stats")
    assert r.status_code == 200
    s = r.json()
    assert s["total"]["total"] == 0 and s["today"]["items"] == [] and len(s["days"]) == 14


# ===================================================================== quota: shared vs own


def test_shared_client_is_a_shared_pool_not_a_count(monkeypatch, quota_files):
    _shared(monkeypatch, quota_files)
    youtube.spend_upload()
    youtube.spend_upload()
    q = youtube.quota_view()
    assert q["mode"] == "shared" and q["exact"] is False and q["pool"] is None
    assert q["mine_today"] == 2 and q["exhausted"] is False
    view = _client().get("/api/youtube/quota").json()
    assert view["mode"] == "shared" and "owner" not in view and "pool_counter" not in view
    assert view["own_console_url"] is None
    # resets at midnight Pacific: 08:00 UTC in winter = 09:00 in Hungary
    assert youtube.next_reset(datetime(2026, 11, 27, 12, 0, tzinfo=UTC)) == datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
    assert youtube.next_reset(datetime(2026, 7, 1, 12, 0, tzinfo=UTC)) == datetime(2026, 7, 2, 7, 0, tzinfo=UTC)


def test_shared_quota_exceeded_message_and_my_count_stays_true(monkeypatch, quota_files):
    _shared(monkeypatch, quota_files)
    youtube.spend_upload()

    class Res:
        status_code = 403

        def json(self):
            return {"error": {"message": "quota", "errors": [{"reason": "quotaExceeded"}]}}

    err = youtube._api_error(Res(), "upload")
    assert err.message == "Today's shared upload limit is used up."
    assert "It resets at" in err.hint and "by hand" in err.hint and "own Google client" in err.hint
    q = youtube.quota_view()
    assert q["exhausted"] is True and q["uploads_left"] == 0 and q["mine_today"] == 1  # not "100 by me"
    with pytest.raises(Exception) as e:
        youtube.check_upload_quota()
    assert "shared upload limit" in str(e.value.message)


def test_own_client_exact_counter(monkeypatch, quota_files):
    _own()
    for _ in range(3):
        youtube.spend_upload()
    q = youtube.quota_view()
    assert q["mode"] == "own" and q["exact"] is True and q["cost_per_upload"] == 1
    assert (q["uploads_left"], q["uploads_limit"]) == (97, 100)
    view = _client().get("/api/youtube/quota").json()
    assert view["own_console_url"].endswith("?project=my-own")
    msg, hint = youtube.quota_exceeded_text()
    assert "100 a day" in msg and "midnight Pacific" in hint


def test_owner_view_and_pool_counter_are_gone():
    """polish-1 (1.2.81): the owner quota view and the prepared shared-pool counter are removed."""
    import importlib.util

    assert importlib.util.find_spec("sharkyclips.poolcounter") is None
    assert _client().put("/api/youtube/quota/settings", json={"owner_view": True}).status_code in (404, 405)

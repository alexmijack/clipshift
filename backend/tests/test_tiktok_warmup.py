"""1.2.116 (Pro): TikTok warm-up in the app — the Pro gate, the job and its safety checks.

The warm-up drives the logged-in TikTok Studio profile with natural, read-only activity
(scroll / watch / occasional like). It is Pro-only, one at a time (dedupe key), and it
stops by itself on a CAPTCHA / verification — none of that is tested here (the browser
module is faked); what is tested is the endpoint's gates and the job wiring.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from sharkyclips import config, license as lic, tiktok_browser as TB
from sharkyclips.web import app as A, multipost as MP, security

FREE_ID = "11111111-2222-3333-4444-555555555555"


def tc() -> TestClient:
    return TestClient(A.app, headers={security.TOKEN_HEADER: security.token()})


def _wait(pred, timeout: float = 5.0) -> bool:
    for _ in range(int(timeout / 0.01)):
        if pred():
            return True
        asyncio.run(asyncio.sleep(0.01))
    return False


@pytest.fixture
def pro_tier():
    """The test machine is the owner's PC (conftest) -> Pro; keep the machine cache fresh."""
    lic._MACHINE_CACHE.clear()
    yield
    lic._MACHINE_CACHE.clear()


@pytest.fixture
def free_tier(monkeypatch):
    """A machine that is NOT the owner's PC -> Free tier (no key file in the throwaway home)."""
    monkeypatch.setenv("CLIPSHIFT_MACHINE_ID", FREE_ID)
    lic._MACHINE_CACHE.clear()
    yield
    lic._MACHINE_CACHE.clear()


@pytest.fixture
def tb(monkeypatch):
    """A fake TikTok browser status: logged in, not busy, Playwright there. The test flips keys."""
    state = {"available": True, "logged_in": True, "busy": False}
    monkeypatch.setattr(TB, "status", lambda: dict(state))
    return state


def test_warmup_blocked_on_free(free_tier, tb):
    r = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 5})
    assert r.status_code == 400
    assert r.json()["code"] == "license_tier"
    assert not any(j.kind == "warmup" for j in A.jobs.jobs())


def test_warmup_view_reports_pro(pro_tier, tb):
    r = tc().get("/api/accounts/tiktok/browser/warmup")
    assert r.status_code == 200
    d = r.json()
    assert d["pro"] is True and d["active"] is None and d["last"] is None


def test_warmup_needs_login(pro_tier, tb):
    tb["logged_in"] = False
    r = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 5})
    assert r.status_code == 400 and "Log in" in r.json()["error"]


def test_warmup_busy(pro_tier, tb):
    tb["busy"] = True
    r = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 5})
    assert r.status_code == 400 and "busy" in r.json()["error"]


def test_warmup_no_playwright(pro_tier, tb):
    tb["available"] = False
    r = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 5})
    assert r.status_code == 400 and "Playwright" in r.json()["error"]


def test_warmup_pro_starts_job_and_dedupes(pro_tier, tb, monkeypatch):
    calls = []
    gate = threading.Event()

    def fake_warmup(**kw):
        calls.append(kw)
        if kw.get("on_progress"):  # one progress tick, like the real one does per action
            kw["on_progress"]({"elapsed": 1.0, "total": 420.0, "scrolls": 3})
        gate.wait(10)  # hold the job "running" so the second POST hits the dedupe key

    monkeypatch.setattr(TB, "warmup_account", fake_warmup)
    try:
        r = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 7})
        assert r.status_code == 200
        job = r.json()
        assert job["kind"] == "warmup" and job["params"] == {"minutes": 7}
        assert _wait(lambda: bool(calls)), "the warm-up job never started"
        # the progress tick landed in the job's detail
        assert _wait(lambda: A.jobs.get(job["id"]).detail.get("actions", {}).get("scrolls") == 3)

        # a second POST while the first runs: the dedupe key returns the same job
        r2 = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 30})
        assert r2.json()["id"] == job["id"]
        view = tc().get("/api/accounts/tiktok/browser/warmup").json()
        assert view["active"] and view["active"]["id"] == job["id"]
    finally:
        gate.set()
    assert _wait(lambda: A.jobs.get(job["id"]).status == "done")
    assert calls and calls[0]["minutes"] == 7 and calls[0]["on_progress"] is not None
    view = tc().get("/api/accounts/tiktok/browser/warmup").json()
    assert view["active"] is None and view["last"]["id"] == job["id"]

    # the minutes are clamped to 1-120
    r3 = tc().post("/api/accounts/tiktok/browser/warmup", json={"minutes": 999})
    assert r3.json()["params"]["minutes"] == 120
    assert _wait(lambda: A.jobs.get(r3.json()["id"]).status == "done")


# ------------------------------------------------- 1.2.116: the daily warm-up schedule (a separate setting)


def _local_at(hour: int, minute: int) -> datetime:
    """An aware datetime for today at hour:minute in the machine's own local time (the schedule
    compares against the user's wall clock, not UTC)."""
    return datetime.now().astimezone().replace(hour=hour, minute=minute, second=0, microsecond=0)


@pytest.fixture
def clean_schedule():
    config.update(tiktok_warmup_schedule={})
    yield
    config.update(tiktok_warmup_schedule={})


def test_schedule_view_defaults(pro_tier, tb, clean_schedule):
    d = tc().get("/api/tiktok/warmup-schedule").json()
    assert d["pro"] is True and d["logged_in"] is True and d["available"] is True
    assert d["schedule"] == {"enabled": False, "at": "18:00", "minutes": 15}
    # active / last mirror the warm-up job list (state varies between tests): just check they are there
    assert "active" in d and "last" in d


def test_schedule_set_and_get(pro_tier, tb, clean_schedule):
    d = tc().post("/api/tiktok/warmup-schedule", json={"enabled": True, "at": "9:5", "minutes": 20}).json()
    assert d["schedule"] == {"enabled": True, "at": "09:05", "minutes": 20}  # the time is padded
    assert config.get("tiktok_warmup_schedule")["at"] == "09:05"


def test_schedule_minutes_clamped(pro_tier, tb, clean_schedule):
    d = tc().post("/api/tiktok/warmup-schedule", json={"enabled": True, "at": "18:00", "minutes": 999}).json()
    assert d["schedule"]["minutes"] == 120


def test_schedule_invalid_time(pro_tier, tb, clean_schedule):
    assert tc().post("/api/tiktok/warmup-schedule", json={"enabled": True, "at": "25:99"}).status_code == 400
    assert tc().post("/api/tiktok/warmup-schedule", json={"enabled": True, "at": "abc"}).status_code == 400
    assert config.get("tiktok_warmup_schedule") == {}  # nothing was saved


def test_schedule_blocked_on_free(free_tier, tb, clean_schedule):
    r = tc().post("/api/tiktok/warmup-schedule", json={"enabled": True, "at": "18:00"})
    assert r.status_code == 400 and r.json()["code"] == "license_tier"


def _fake_warmup(monkeypatch, calls):
    monkeypatch.setattr(TB, "warmup_account", lambda **kw: calls.append(kw))


def test_tick_disabled(pro_tier, tb, clean_schedule, monkeypatch):
    calls = []
    _fake_warmup(monkeypatch, calls)
    config.update(tiktok_warmup_schedule={"enabled": False, "at": "12:00", "minutes": 5})
    assert MP.warmup_tick(_local_at(23, 59)) == [] and not calls


def test_tick_not_due_yet(pro_tier, tb, clean_schedule, monkeypatch):
    calls = []
    _fake_warmup(monkeypatch, calls)
    config.update(tiktok_warmup_schedule={"enabled": True, "at": "23:00", "minutes": 5})
    assert MP.warmup_tick(_local_at(0, 1)) == [] and not calls  # 00:01 is far before ~23:00


def test_tick_starts_when_due_and_once_a_day(pro_tier, tb, clean_schedule, monkeypatch):
    calls = []

    def fake_warmup(**kw):
        calls.append(kw)
        if kw.get("on_progress"):
            kw["on_progress"]({"elapsed": 1.0, "total": 300.0, "scrolls": 2})

    monkeypatch.setattr(TB, "warmup_account", fake_warmup)
    config.update(tiktok_warmup_schedule={"enabled": True, "at": "12:00", "minutes": 5})
    now = _local_at(23, 59)  # past 12:00 +- 15 min: due
    acts = MP.warmup_tick(now)
    assert acts and acts[0].startswith("warmup:")
    assert config.get("tiktok_warmup_schedule")["last_done"] == now.astimezone().date().isoformat()
    assert _wait(lambda: bool(calls)), "the scheduled warm-up never started"
    assert calls[0]["minutes"] == 5 and calls[0]["mute"] is True  # sound off, the set length
    assert _wait(lambda: any(j.kind == "warmup" and j.status == "done" for j in A.jobs.jobs()))
    assert MP.warmup_tick(now) == [] and len(calls) == 1  # once a day: the second tick does nothing


def test_tick_needs_login(pro_tier, tb, clean_schedule, monkeypatch):
    calls = []
    _fake_warmup(monkeypatch, calls)
    tb["logged_in"] = False
    config.update(tiktok_warmup_schedule={"enabled": True, "at": "12:00", "minutes": 5})
    assert MP.warmup_tick(_local_at(23, 59)) == [] and not calls


def test_tick_waits_while_the_browser_is_busy(pro_tier, tb, clean_schedule, monkeypatch):
    calls = []
    _fake_warmup(monkeypatch, calls)
    tb["busy"] = True
    config.update(tiktok_warmup_schedule={"enabled": True, "at": "12:00", "minutes": 5})
    assert MP.warmup_tick(_local_at(23, 59)) == [] and not calls
    assert config.get("tiktok_warmup_schedule").get("last_done") is None  # retries next minute

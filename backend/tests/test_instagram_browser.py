"""1.2.117: automatic Instagram posting through instagram.com in ClipShift' own browser profile.

The posting flow itself is driven by the shared browser lane (multipost) exactly like TikTok Studio,
so the end-to-end "the dialog gets filled and the Share is clicked" is the same code path tested in
test_tiktok_browser.py. These tests cover the parts that need no real browser: the caption split,
the "Instagram has no planner" rule, the login state machine, the mode / account wiring, the
browser-lane helpers and the orphan-browser cleanup."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from sharkyclips import config, instagram_browser as IB, platforms as PF
from test_publishing import cfg  # noqa: F401 - fixture (throwaway home)

CAPTION = ("Title line\n\nDescription here.\n\n#lol #shorts\n\nYouTube: https://youtube.com/@democreator")


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A browser folder + state file of its own (the module's real one stays untouched)."""
    monkeypatch.setattr(IB, "root", lambda: tmp_path / "browser")
    IB._save(logged_in=False, username=None, login_at=None, checked_at=None, blocked=None, channel=None)
    return tmp_path / "browser"


def _logged_in(root) -> None:
    (root / "instagram-profile").mkdir(parents=True, exist_ok=True)
    IB._save(logged_in=True, username="fakeuser", login_at=time.time(), checked_at=time.time(), blocked=None)


# ---------------------------------------------------------------- caption + the no-planner rule


def test_split_caption_puts_the_hashtags_last():
    body, tags = IB.split_caption(CAPTION)
    assert tags == ["#lol", "#shorts"]
    assert "#" not in body and body.startswith("Title line")  # socials before the hashtags
    assert IB.expected_text(body, tags).endswith("#lol #shorts")


def test_instagram_has_no_planner_so_a_time_is_never_handed_to_the_site():
    now = datetime.now(timezone.utc)
    for delta in (timedelta(minutes=10), timedelta(hours=3), timedelta(days=2), timedelta(days=30)):
        assert IB.in_window(now + delta, now) is False  # the publish loop posts at the planned time


# ---------------------------------------------------------------- the login state machine


def test_status_pill_tracks_the_login(root):
    assert IB.status()["pill"] == "not_connected" and not IB.status()["logged_in"]
    _logged_in(root)
    assert IB.status()["pill"] == "ok" and IB.status()["username"] == "fakeuser"
    IB._save(logged_in=False)
    assert IB.status()["pill"] == "signed_out"


def test_a_block_shows_as_needs_you_and_clears(root):
    _logged_in(root)
    IB.note_block("captcha", "Instagram asked for a CAPTCHA.")
    assert IB.status()["pill"] == "attention" and IB.blocked()["reason"] == "captcha"
    assert not IB.ready()  # a stopped account posts nothing until it is checked again
    IB.clear_block()
    assert IB.blocked() is None and IB.status()["pill"] == "ok"


def test_a_login_block_also_marks_signed_out(root):
    _logged_in(root)
    IB.note_block("login", "Instagram logged ClipShift out.")
    assert not IB._load()["logged_in"]  # a login wall means the session is gone


def test_ready_needs_the_profile_folder(root):
    IB._save(logged_in=True, blocked=None)  # logged in but the profile folder is gone
    assert not IB.logged_in() and not IB.ready()
    _logged_in(root)
    assert IB.ready()


# ---------------------------------------------------------------- the browser-lane helpers


def test_browser_module_and_post_url_per_platform():
    from sharkyclips import tiktok_browser as TB
    from sharkyclips.web import multipost as MP

    assert MP._browser_mod("reels") is IB
    assert MP._browser_mod("tiktok") is TB
    assert MP._post_url("tiktok", "steve") == "https://www.tiktok.com/@steve"
    assert MP._post_url("reels", "steve") == "https://www.instagram.com/steve"
    assert MP._post_url("reels", None) is None


def test_clip_title_is_the_first_caption_line():
    from sharkyclips.web import multipost as MP

    rec = {"caption": "My big title\nmore text\n\n#lol"}
    assert MP._clip_title(None, "c01", rec, "reels") == "My big title"


# ---------------------------------------------------------------- mode / account wiring


def test_reels_browser_mode_needs_the_login(cfg, monkeypatch):  # noqa: F811
    config.update(platform_modes={"reels": "browser"})
    monkeypatch.setattr(IB, "ready", lambda: False)
    assert PF.mode("reels") == "semi"  # not logged in yet: by hand
    monkeypatch.setattr(IB, "ready", lambda: True)
    assert PF.mode("reels") == "browser"
    config.update(platform_modes={})


def test_set_mode_reels_browser_requires_the_login(cfg, monkeypatch):  # noqa: F811
    from sharkyclips.errors import ClipShiftError

    monkeypatch.setattr(IB, "logged_in", lambda: False)
    with pytest.raises(ClipShiftError):
        PF.set_mode("reels", "browser")
    monkeypatch.setattr(IB, "logged_in", lambda: True)
    PF.set_mode("reels", "browser")  # logged in: it sticks
    assert (config.get("platform_modes") or {}).get("reels") == "browser"
    config.update(platform_modes={})


def test_account_shows_the_browser_login_instead_of_the_api(cfg, monkeypatch):  # noqa: F811
    monkeypatch.setattr(IB, "status", lambda: {"logged_in": True, "username": "fakeuser", "pill": "ok",
                                               "login_at": 123.0, "blocked": None})
    PF.forget("reels")
    a = PF.account("reels")
    assert a["connected"] and a["via"] == "browser" and a["handle"] == "fakeuser"
    assert a["browser"]["logged_in"] and a["health"]["pill"] == "ok"


# ---------------------------------------------------------------- the browser a restart orphaned


class _FakeProc:
    def __init__(self, pid: int, cmdline: list, create_time: float):
        self.info = {"pid": pid, "cmdline": cmdline, "create_time": create_time}


def _mock_procs(monkeypatch, procs) -> None:
    monkeypatch.setattr(IB.psutil, "process_iter", lambda attrs: iter(procs))


def test_automation_pids_pick_only_the_old_automation_browsers(root, monkeypatch):
    prof = str(IB.profile_dir())
    other = str(IB.profile_dir().parent / "other-profile")
    procs = [
        _FakeProc(1, [r"C:\Chrome\chrome.exe", f"--user-data-dir={prof}", "--remote-debugging-pipe"], 100.0),
        _FakeProc(2, [r"C:\Chrome\chrome.exe", f"--user-data-dir={prof}", "--new-window",
                      "https://www.instagram.com/accounts/login"], 100.0),  # a plain login window: no marker
        _FakeProc(3, [r"C:\Chrome\chrome.exe", f"--user-data-dir={other}", "--remote-debugging-pipe"], 100.0),
        _FakeProc(4, [r"C:\Chrome\chrome.exe", f"--user-data-dir={prof}", "--remote-debugging-pipe"], 900.0),
    ]
    _mock_procs(monkeypatch, procs)
    assert IB._profile_automation_pids(since=500.0) == [1]  # old + our profile + the marker
    assert IB._profile_automation_pids() == [1, 4]  # no age filter: both automation browsers


def test_orphan_cleanup_closes_the_browser_a_restart_left_behind(root, monkeypatch):
    _mock_procs(monkeypatch, [
        _FakeProc(100, [r"C:\Chrome\chrome.exe", f"--user-data-dir={IB.profile_dir()}",
                        "--remote-debugging-pipe"], 1000.0),
    ])
    monkeypatch.setattr(IB, "_profile_pids", lambda: [100])
    closed = []
    monkeypatch.setattr(IB, "_close_profile_browser", lambda: closed.append(True) or 1)
    assert IB.close_orphan_automation(since=2000.0) == 1
    assert closed == [True]


def test_orphan_cleanup_leaves_a_plain_login_window_alone(root, monkeypatch):
    _mock_procs(monkeypatch, [
        _FakeProc(200, [r"C:\Chrome\chrome.exe", f"--user-data-dir={IB.profile_dir()}", "--new-window",
                        "https://www.instagram.com/accounts/login"], 500.0),
    ])
    monkeypatch.setattr(IB, "_profile_pids", lambda: [200])
    monkeypatch.setattr(IB, "_close_profile_browser", lambda: pytest.fail("a login window is the user's"))
    assert IB.close_orphan_automation(since=1000.0) == 0

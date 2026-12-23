"""1.2.78: YouTube link imports never fail silently (bot check, old download tool, sign-in cookies)."""

from __future__ import annotations

import subprocess
import sys
import types

import pytest

from sharkyclips import config, ingest, ytdlp_tool
from sharkyclips.errors import ClipShiftError

YT = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
BOT = ("ERROR: [youtube] aqz-KE-bpKQ: Sign in to confirm you’re not a bot. Use --cookies-from-browser or "
       "--cookies for the authentication. See  https://github.com/yt-dlp/yt-dlp/wiki/FAQ")
FORMATS = "ERROR: [youtube] aqz-KE-bpKQ: Requested format is not available. Use --list-formats for a list"


@pytest.fixture(autouse=True)
def _no_cookies():
    config.update(ytdlp_cookies_browser="", ytdlp_cookies_file="")
    yield
    config.update(ytdlp_cookies_browser="", ytdlp_cookies_file="")


def test_bot_check_is_named_and_offers_the_fixes():
    e = ingest._download_error(Exception(BOT), YT)
    assert e.code == "yt_bot_check"
    assert "not a bot" in e.message and "age-restricted" not in e.message  # 1.2.77 called it age-restricted
    assert "browser" in e.hint and "drop the file" in e.hint
    with_cookies = ingest._download_error(Exception(BOT), YT, used_cookies=True)
    assert with_cookies.code == "yt_bot_check" and "even with your browser" in with_cookies.message
    for text in ("HTTP Error 429: Too Many Requests", "The provided PO Token was rejected"):
        assert ingest._download_error(Exception(text), YT).code == "yt_bot_check"


def test_old_download_tool_and_cookie_problems():
    e = ingest._download_error(Exception(FORMATS), YT)
    assert e.code == "yt_tool_outdated" and "update the download tool" in e.hint.lower()
    n = ingest._download_error(Exception("[youtube] x: n challenge solving failed: Some formats may be missing"), YT)
    assert n.code == "yt_tool_outdated"
    config.update(ytdlp_cookies_browser="chrome")
    c = ingest._download_error(Exception("Could not copy Chrome cookie database. See ..."), YT, used_cookies=True)
    assert c.code == "yt_cookies_failed" and "Close that browser" in c.hint and "Chrome" in c.message
    # without cookies the same words don't mean a cookie problem
    assert ingest._download_error(Exception("could not find the video"), YT).code == "download_failed"


def test_login_and_other_sites_keep_their_messages():
    age = ingest._download_error(Exception("ERROR: [youtube] x: Sign in to confirm your age. This video may be"), YT)
    assert age.code == "login_required" and "age-restricted" in age.message
    priv = ingest._download_error(Exception("ERROR: [youtube] x: Private video. Sign in if you've been granted access"), YT)
    assert priv.code == "login_required"
    tw = ingest._download_error(Exception("ERROR: [twitch:vod] 123: HTTP Error 404"), "https://www.twitch.tv/videos/123")
    assert tw.code == "download_failed" and "yt-dlp" in tw.hint
    assert ytdlp_tool.classify(BOT, "https://kick.com/x/videos/1", False) is None


def test_cookies_only_for_youtube_links(tmp_path):
    assert ytdlp_tool.cookie_opts(YT) == {}
    config.update(ytdlp_cookies_browser="firefox")
    assert ytdlp_tool.cookie_opts(YT) == {"cookiesfrombrowser": ("firefox",)}
    assert ytdlp_tool.cookie_opts("https://youtu.be/aqz-KE-bpKQ") == {"cookiesfrombrowser": ("firefox",)}
    for other in ("https://www.twitch.tv/videos/1", "https://kick.com/a/videos/b", "https://notyoutube.com/watch?v=1",
                  "https://youtube.com.evil.example/watch?v=1"):
        assert ytdlp_tool.cookie_opts(other) == {}, other
    jar = tmp_path / "cookies.txt"
    jar.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tX\tY\n", encoding="utf-8")
    config.update(ytdlp_cookies_file=str(jar))
    assert ytdlp_tool.cookie_opts(YT) == {"cookiefile": str(jar)}  # a file wins over the browser
    config.update(ytdlp_cookies_browser="netscape-navigator", ytdlp_cookies_file="")
    assert ytdlp_tool.cookie_opts(YT) == {}  # unknown browser = off


def test_ingest_passes_cookies_and_raises_the_coded_error(monkeypatch):
    seen: list[dict] = []

    class FakeYDL:
        def __init__(self, opts):
            seen.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            raise Exception(BOT)

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=FakeYDL))
    monkeypatch.setattr(ingest, "require_module", lambda *a, **k: sys.modules["yt_dlp"])
    monkeypatch.setattr("sharkyclips.netguard.check_public_url", lambda url: None)
    config.update(ytdlp_cookies_browser="firefox")
    with pytest.raises(ClipShiftError) as ei:
        ingest._ingest_url(YT)
    assert ei.value.code == "yt_bot_check" and "even with your browser" in ei.value.message
    assert seen[0]["cookiesfrombrowser"] == ("firefox",)
    seen.clear()
    from sharkyclips import vodfetch  # 1.2.95: Twitch's own data not answering -> the yt-dlp way, still no YouTube sign-in

    def no_answer(url, http=None):
        raise vodfetch.PathFailed("offline test")

    monkeypatch.setattr(vodfetch, "lookup", no_answer)
    with pytest.raises(ClipShiftError):
        ingest._ingest_url("https://www.twitch.tv/videos/123")
    assert "cookiesfrombrowser" not in seen[0]


def test_job_error_keeps_the_code(tmp_path):
    import time

    from sharkyclips.web.jobs import JobManager

    jm = JobManager(store=tmp_path / "_queue.json")

    def boom(job):
        raise ClipShiftError("YouTube asks ...", "Fix: ...", code="yt_bot_check")

    job = jm.submit("import", "io", None, {"source": YT}, boom, dedupe=False)
    for _ in range(200):
        if job.status in ("error", "done"):
            break
        time.sleep(0.05)
    assert job.status == "error" and job.error["code"] == "yt_bot_check"


def test_settings_api_and_tool_update(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    c = TestClient(app)
    r = c.get("/api/import/youtube")
    assert r.status_code == 200 and r.json()["browser"] == "" and "firefox" in r.json()["browsers"]
    assert c.put("/api/import/youtube", json={"browser": "Firefox"}).json()["browser"] == "firefox"
    assert c.put("/api/import/youtube", json={"browser": "lynx"}).status_code == 400
    bad = tmp_path / "notes.txt"
    bad.write_text("hello", encoding="utf-8")
    assert c.put("/api/import/youtube", json={"file": str(bad)}).status_code == 400
    good = tmp_path / "cookies.txt"
    good.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    assert c.put("/api/import/youtube", json={"file": str(good)}).json()["file"] == str(good.resolve())
    assert c.put("/api/import/youtube", json={"browser": "", "file": ""}).json() | {"browsers": []} == {
        "browser": "", "file": "", "browsers": [], "tool_version": ytdlp_tool.version()}

    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(ytdlp_tool.subprocess, "run", fake_run)
    r = c.post("/api/import/youtube/update-tool")
    assert r.status_code == 200 and calls and calls[0][1:5] == ["-m", "pip", "install", "--upgrade"]
    assert "yt-dlp[default,curl-cffi]" in calls[0]  # 1.2.95: curl_cffi lets yt-dlp look like a browser (Kick)
    monkeypatch.setattr(ytdlp_tool.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "ERROR: no network"))
    r = c.post("/api/import/youtube/update-tool")
    assert r.status_code == 400 and "no network" in r.json()["hint"]


def test_download_error_has_no_console_colour_codes():
    """1.2.83 (found while checking issue #35): yt-dlp's coloured "ERROR:" showed up in the app
    as "[0;31m[0m"."""
    from sharkyclips import ingest

    exc = RuntimeError("ERROR: \x1b[0;31m\x1b[0m [vimeo] 123: Unable to download webpage: timed out")
    err = ingest._download_error(exc, "https://vimeo.com/123")
    assert "\x1b" not in err.message and "[0;31m" not in err.message
    assert err.message.startswith("Download failed: [vimeo] 123")


def test_missing_video_says_so_instead_of_update_the_tool():
    from sharkyclips import ingest

    exc = RuntimeError("ERROR: \x1b[0;31m\x1b[0m [youtube] zzzzzzzzzz0: This video is unavailable")
    err = ingest._download_error(exc, "https://www.youtube.com/watch?v=zzzzzzzzzz0")
    assert err.code == "video_unavailable" and "can't be found" in err.message
    assert "pip" not in (err.hint or "") and "yt-dlp" not in (err.hint or "")

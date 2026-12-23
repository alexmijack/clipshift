"""1.2.108 "a Short is never shared as a normal video": the strict file check before an upload (shape, pixel
shape, rotation, length to the frame, container), #Shorts, the Short's own link, and YouTube's answer after it."""

from __future__ import annotations

import json
import time

import pytest

import shortfile
from sharkyclips import history, shortscheck, shortsfmt, youtube
from sharkyclips.errors import ClipShiftError
from test_publishing import _clean_projects, _drive, _project, _ready, cfg, yt  # noqa: F401 - fixtures
from sharkyclips import easy as E, publishing as P

ff = pytest.mark.requires_ffmpeg


def _fits(path):
    i = shortsfmt.probe(path)
    assert (i["width"], i["height"], i["sar"], i["rotation"]) == (1080, 1920, 1.0, 0)
    assert i["duration"] <= 180.0 and i["video_codec"] == "h264" and shortsfmt.check(path, "youtube")["ok"]
    return i


@ff
def test_a_correct_clip_goes_out_unchanged(tmp_path):
    src = shortfile.make(tmp_path / "ok.mp4")
    h = src.read_bytes()
    assert shortsfmt.ensure(src, "youtube", tmp_path / "fix") == (src, [])
    assert src.read_bytes() == h and not (tmp_path / "fix").exists()


@ff
@pytest.mark.parametrize("name, kw, problem", [
    ("wide", {"size": "640x360"}, "not_vertical"),
    ("almost", {"size": "1080x1900"}, "not_vertical"),  # 9:15.8
    ("small", {"size": "720x1280"}, "not_1080"),
    ("sar", {"vf": "setsar=4/3"}, "not_square"),
    ("squeezed", {"size": "1440x1080", "vf": "setsar=3/4"}, "not_square"),
])
def test_a_wrong_shape_is_fixed(tmp_path, name, kw, problem):
    src = shortfile.make(tmp_path / f"{name}.mp4", **kw)
    res = shortsfmt.check(src, "youtube")
    assert problem in res["problems"] and res["fixable"]
    out, fixed = shortsfmt.ensure(src, "youtube", tmp_path / "fix")
    assert out != src and problem in fixed
    _fits(out)


@ff
def test_a_rotated_file_is_turned_upright(tmp_path):
    flat = shortfile.make(tmp_path / "flat.mp4", size="1920x1080")
    src = tmp_path / "rot.mp4"  # a phone's file: 1920x1080 pixels + "turn me by 90"
    import shutil
    import subprocess

    subprocess.run([shutil.which("ffmpeg"), "-y", "-v", "error", "-display_rotation", "90", "-i", str(flat), "-c", "copy",
                    str(src)], check=True, capture_output=True)
    info = shortsfmt.probe(src)
    assert info["rotation"] in (90, 270) and info["shown"] == [1080, 1920]
    assert "rotated" in shortsfmt.check(src, "youtube")["problems"]
    out, fixed = shortsfmt.ensure(src, "youtube", tmp_path / "fix")
    assert "rotated" in fixed
    _fits(out)


@ff
def test_the_length_limit_holds_to_the_frame(tmp_path):
    ok = shortfile.make(tmp_path / "ok.mp4", seconds=180.0, audio=False)
    assert "too_long" not in shortsfmt.check(ok, "youtube")["problems"]
    for s in (180.1, 181.0):
        src = shortfile.make(tmp_path / f"l{s}.mp4", seconds=s)
        assert "too_long" in shortsfmt.check(src, "youtube")["problems"]
        out, fixed = shortsfmt.ensure(src, "youtube", tmp_path / "fix")
        assert "too_long" in fixed and _fits(out)["duration"] > 178
    # the sound runs past the picture: that counts too
    info = shortsfmt.probe(ok)
    assert "too_long" in shortsfmt.check(None, "youtube", {**info, "duration": 180.02})["problems"]


@ff
def test_what_cant_be_fixed_is_not_shared_and_says_why(tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"\0" * 5000)
    with pytest.raises(ClipShiftError, match="can't be read"):
        shortsfmt.ensure(bad, "youtube", tmp_path / "fix")
    with pytest.raises(ClipShiftError, match="too long"):
        shortsfmt.ensure(shortfile.make(tmp_path / "long.mp4", seconds=205, size="108x192", audio=False), "youtube", tmp_path / "fix")


def test_shorts_tag_is_added_once():
    tag = youtube.with_shorts_tag
    assert tag("Huge play", "What a moment.\n\n#gaming #clutch") == "What a moment.\n\n#gaming #clutch #Shorts"
    assert tag("Huge play", "What a moment.") == "What a moment.\n\n#Shorts" and tag("x", "") == "#Shorts"
    assert tag("Huge play #shorts", "What a moment.") == "What a moment."
    assert tag("Huge play", "a #Shorts b") == "a #Shorts b"
    assert tag("Huge play", "#shortsighted").endswith("#Shorts")
    assert len(tag("x", "y" * 6000)) <= 4900


# ===================================================================== after the upload


@ff
def test_youtube_is_asked_and_the_history_knows(yt, monkeypatch):  # noqa: F811
    p = _project("pub-kind", 2)
    for cid in ("c01", "c02"):
        _ready(p, cid)
        P.patch(P.key_of(p.id, cid), now=True)
    _drive()
    rows = {r["clip_id"]: r for r in history.load()["posts"]}
    assert len(yt.videos) == 2 and all(r["short"] and r["url"] == shortscheck.short_url(r["video_id"]) for r in rows.values())
    for v in yt.videos.values():
        v["status"]["privacyStatus"] = "public"
    history.patch_post(rows["c01"]["key"], {"private": False, "out_at": None})
    history.patch_post(rows["c02"]["key"], {"private": False, "out_at": None})
    normal = rows["c02"]["video_id"]
    yt.normal_videos = [normal]
    notices = len([n for n in E.notices(0)["items"] if n["kind"] == "not_short"])
    now = time.time()
    assert shortscheck.run(now) == []  # too early: YouTube is still working on it
    got = shortscheck.run(now + 120)
    assert sorted(got) == sorted([f"short:{rows['c01']['video_id']}", f"video:{normal}"])
    by = {r["clip_id"]: r for r in history.search()["rows"]}
    assert by["c01"]["yt_kind"] == "short" and not by["c02"].get("yt_kind")  # a "no" isn't believed at once
    assert shortscheck.run(now + 130) == []
    assert shortscheck.run(now + 3600) == [f"video:{normal}"]
    by = {r["clip_id"]: r for r in history.search()["rows"]}
    assert by["c02"]["yt_kind"] == "video" and by["c02"]["url"].endswith(normal)
    new = [n for n in E.notices(0)["items"] if n["kind"] == "not_short"]
    assert len(new) == notices + 1 and "Huge play 2" in new[-1]["body"]
    assert shortscheck.run(now + 9e6) == []  # answered: never asked again


def test_private_planned_and_wide_videos_are_not_asked(cfg, monkeypatch):  # noqa: F811
    asked = []
    monkeypatch.setattr(shortscheck, "ask", lambda v: asked.append(v) or "unknown")
    now = time.time()
    later = P.iso(P.now_utc().replace(year=P.now_utc().year + 1))
    base = {"platform": "youtube", "at": "2026-01-01T00:00:00+00:00", "project_id": "x", "clip_id": "c"}
    history._save({**history.load(), "posts": [
        {**base, "key": "1", "video_id": "priv", "private": True}, {**base, "key": "2", "video_id": "wide", "wide": True},
        {**base, "key": "3", "video_id": "plan", "out_at": later}, {**base, "key": "4", "video_id": None},
        {**base, "key": "5", "video_id": "t", "platform": "tiktok"}, {**base, "key": "6", "video_id": "go"}]})
    assert shortscheck.run(now) == ["unknown:go"] and asked == ["go"]
    for _ in range(40):
        now += 7 * 3600
        shortscheck.run(now)
    assert 0 < len(asked) <= shortscheck.MAX_TRIES  # not forever
    history._save({**history.load(), "posts": []})


def test_the_full_video_is_left_alone():
    """The long video's upload never goes through the Short rules."""
    import inspect

    from sharkyclips import fullvideo
    from sharkyclips.web import fullvideo_api as CA

    for mod in (fullvideo, CA):
        src = inspect.getsource(mod)
        assert "shortsfmt" not in src and "with_shorts_tag" not in src
    assert json.dumps(shortsfmt.RULES["youtube"]["max_s"]) == "180.0"

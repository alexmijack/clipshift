"""1.2.82 (phase 11): clip boundaries and editing.

- the aftermath after a moment stays in the clip (talk / laughter until a natural silence, never a
  cut sentence)
- the trim timeline can move the start / end past the found cut, inside the full video
- a clip made by hand from the full video goes through the same flow (render, poster, board)
- one platform limit (shortsfmt.clip_limits) that no path can go past
- the card's picture is the real first frame of the shared video
- polish leftovers: stuck uploads only when really stuck, no home badge, no Meta notes when it is off
"""
from __future__ import annotations

import json
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from sharkyclips import shortsfmt


@pytest.fixture(autouse=True)
def _no_leftover_projects():
    from sharkyclips import config

    before = set(config.workspace_dir().iterdir())
    yield
    for d in set(config.workspace_dir().iterdir()) - before:
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


# ===================================================================== one limit


def test_the_limit_lives_in_one_place():
    lim = shortsfmt.clip_limits()
    assert lim["max_s"] == min(r["max_s"] for r in shortsfmt.RULES.values()) == 180
    assert lim["limited_by"] == "youtube" and lim["min_s"] == shortsfmt.CLIP_MIN_S == 5.0
    assert set(lim["by"]) == set(shortsfmt.RULES)
    assert shortsfmt.cap_range(10, 400) == (10.0, 190.0)
    assert shortsfmt.cap_range(10, 50) == (10.0, 50.0)
    assert shortsfmt.clip_max_s(["tiktok"]) == shortsfmt.RULES["tiktok"]["max_s"]
    assert shortsfmt.fmt_len(180) == "3 minutes" and shortsfmt.fmt_len(90) == "90 seconds"


def test_meta_tells_the_ui_the_limit():
    from test_publishing import _client

    with _client() as c:
        assert c.get("/api/meta").json()["clip_limits"]["max_s"] == shortsfmt.clip_max_s()


def test_an_old_trim_past_the_limit_is_capped_everywhere():
    """effective_cand is what every render / preview / upload reads: an old review.json with a
    5-minute trim (allowed before 1.2.82) still gives a clip within the limit."""
    from sharkyclips.web import state

    cand = {"id": "c01", "start": 100.0, "end": 130.0}
    eff = state.effective_cand(cand, {"edits": {"c01": {"start": 90.0, "end": 400.0}}})
    assert eff["start"] == 90.0 and eff["end"] == 90.0 + shortsfmt.clip_max_s()
    assert eff["duration"] <= shortsfmt.clip_max_s()


def test_the_nudges_never_go_past_the_limit():
    from sharkyclips import shaping

    words = [{"start": float(t), "end": t + 0.4, "word": "a."} for t in range(0, 600, 2)]
    ar = shaping.Around(words, 0.0, np.full(2400, -30.0, np.float32), None, -30.0, 600.0, "gaming", [])
    cand = {"id": "c01", "start": 100.0, "end": 278.0}
    tgt = {"min": 20.0, "max": 60.0}
    for action in ("later", "earlier", "long"):
        s, e = shaping.nudge(ar, cand, 100.0, 278.0, action, tgt, 0.0, 600.0)
        assert e - s <= shortsfmt.clip_max_s() + 1e-6, (action, s, e)


def _long_project(pid: str, seconds: float = 400.0):
    """A project whose meta says it is long (the edit / manual checks read the duration only)."""
    from sharkyclips.project import write_json_atomic
    from test_publishing import _project

    project = _project(pid, 2)
    meta = json.loads((project.dir / "meta.json").read_text())
    write_json_atomic(project.dir / "meta.json", {**meta, "duration": seconds})
    return project


def test_manual_clips_follow_the_platform_limit():
    from sharkyclips.edit import manual
    from sharkyclips.errors import ClipShiftError

    project = _long_project("p11-manual-cap")
    with pytest.raises(ClipShiftError) as err:
        manual.add(project, 10.0, 10.0 + shortsfmt.clip_max_s() + 5)
    assert err.value.code == "too_long" and "3 minutes" in str(err.value)
    with pytest.raises(ClipShiftError):
        manual.add(project, 10.0, 11.0)  # shorter than the shortest clip
    c = manual.add(project, 10.0, 10.0 + shortsfmt.clip_max_s())
    assert c["manual"] and c["end"] - c["start"] <= shortsfmt.clip_max_s()


def test_the_edit_endpoint_extends_past_the_cut_but_not_past_the_limit():
    from sharkyclips.web import state
    from test_publishing import _client

    project = _long_project("p11-extend")
    with _client() as c:
        # c01 was found at 1-6 s: the timeline moves the end far past it (the full video is there)
        r = c.post(f"/api/easy/clips/{project.id}/c01/edit", json={"start": 0.5, "end": 40.0})
        assert r.status_code == 200, r.text
        eff = state.effective_cand(next(x for x in state.load_highlights(project)["candidates"] if x["id"] == "c01"),
                                   state.load_review(project))
        assert (eff["start"], eff["end"]) == (0.5, 40.0)
        r = c.post(f"/api/easy/clips/{project.id}/c01/edit", json={"start": 0.5, "end": 0.5 + shortsfmt.clip_max_s() + 10})
        assert r.status_code == 400 and r.json()["code"] == "too_long"
        # the range saved before is untouched
        assert state.load_review(project)["edits"]["c01"]["end"] == 40.0
        # never past the video's end
        c.post(f"/api/easy/clips/{project.id}/c01/edit", json={"start": 300.0, "end": 900.0})
        assert state.load_review(project)["edits"]["c01"]["end"] == 400.0


# ===================================================================== post-roll


def _w(spec):
    """[(start, end, text)] -> word objects; a word ending in . ! ? ends a sentence."""
    return [SimpleNamespace(start=a, end=b, word=t, ends_sentence=t.endswith((".", "!", "?"))) for a, b, t in spec]


def _ctx(words, duration=200.0, boundary="reaction"):
    return SimpleNamespace(words=words, word_starts=np.array([w.start for w in words]),
                           mode=SimpleNamespace(boundary=boundary), duration=duration)


def _curve(duration=200, peak=10, echo_until=0):
    c = np.full(duration, 0.1)
    c[peak] = 1.0
    c[peak + 1:echo_until] = 0.4  # the room is still loud (laughing, shouting)
    return c


KILL = [(8.0, 8.5, "one"), (8.6, 9.0, "two"), (9.1, 9.6, "three"), (9.7, 10.2, "four"), (10.3, 11.0, "PENTA!")]
# the friend mocks the K/D/A right after: talk with short pauses until 25.0, then 30 s of silence
AFTER = [(11.6, 12.0, "nine"), (12.1, 12.5, "twelve"), (12.6, 13.2, "after"), (13.3, 13.8, "the"),
         (13.9, 14.6, "penta!"), (15.4, 15.8, "four"), (15.9, 16.6, "twelve!"), (17.5, 17.9, "what"),
         (18.0, 18.3, "a"), (18.4, 19.0, "score."), (20.2, 20.6, "you"), (20.7, 21.2, "carried"),
         (21.3, 21.6, "us"), (21.7, 22.4, "though!"), (23.0, 23.5, "haha"), (23.6, 25.0, "anyway."),
         (55.0, 55.4, "next"), (55.5, 56.0, "round.")]


def test_post_roll_keeps_the_aftermath_until_the_silence():
    from sharkyclips.highlights import candidates as C

    words = _w(KILL + AFTER)
    hype = SimpleNamespace(results={})
    new = C.post_roll(_ctx(words), hype, _curve(echo_until=26), 10, 5.0, 11.35)
    assert 25.0 <= new <= 25.4, new  # the whole reaction, cut in the silence after "anyway."
    assert new < 55.0  # the next round's talk stays out


def test_post_roll_never_stops_in_the_middle_of_a_sentence():
    from sharkyclips.highlights import candidates as C

    # the moment's echo is over (quiet curve), but the found end falls inside a sentence that goes on
    words = _w(KILL[:-1] + [(10.3, 11.0, "penta"), (11.5, 11.9, "and"), (12.0, 12.3, "then"), (12.4, 12.8, "he"), (12.9, 13.6, "said"),
                       (13.7, 14.4, "gg."), (15.0, 15.4, "ok"), (15.5, 16.0, "so"), (16.1, 16.4, "we")])
    new = C.post_roll(_ctx(words), SimpleNamespace(results={}), _curve(echo_until=0), 10, 5.0, 11.35)
    assert 14.4 <= new <= 14.8, new  # the sentence is finished, the calm talk after it is not added


def test_post_roll_follows_laughter_even_when_the_hype_is_gone():
    from sharkyclips.highlights import candidates as C

    words = _w(KILL + AFTER)
    laugh = np.zeros(200)
    laugh[11:26] = 0.9
    hype = SimpleNamespace(results={"laughter": SimpleNamespace(scores=laugh)})
    new = C.post_roll(_ctx(words), hype, _curve(echo_until=0), 10, 5.0, 11.35)
    assert new >= 25.0, new


def test_post_roll_respects_the_limit_and_ends_on_a_finished_sentence():
    from sharkyclips.highlights import candidates as C

    words = _w(KILL + AFTER)
    new = C.post_roll(_ctx(words), SimpleNamespace(results={}), _curve(echo_until=26), 10, 0.0, 11.35, cap=20.0)
    assert new <= 20.0, new
    assert 19.0 <= new, new  # back to "what a score." (19.0), never "you carried us" cut off
    # the platform limit is the hard cap even when a bigger cap is asked for
    long_words = _w([(float(t), t + 0.5, "ha") for t in range(11, 400)])
    new = C.post_roll(_ctx(long_words, duration=400.0), SimpleNamespace(results={}), _curve(400, echo_until=400), 10,
                      5.0, 11.0, cap=1000.0)
    assert new - 5.0 <= shortsfmt.clip_max_s()


def test_post_roll_changes_nothing_after_a_silence_or_outside_reaction_modes():
    from sharkyclips.highlights import candidates as C

    words = _w(KILL + [(30.0, 30.5, "later."), (31.0, 31.5, "talk.")])
    assert C.post_roll(_ctx(words), SimpleNamespace(results={}), _curve(echo_until=40), 10, 5.0, 11.35) == 11.35
    words = _w(KILL + AFTER)
    assert C.post_roll(_ctx(words, boundary="sentence"), SimpleNamespace(results={}), _curve(echo_until=26), 10,
                       5.0, 11.35) == 11.35


# ===================================================================== a clip made by hand + poster


def _first_frame(path, dest):
    subprocess.run([shutil.which("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
                    "-frames:v", "1", "-vf", "scale=320:-2", str(dest)], check=True, capture_output=True)
    from PIL import Image

    return np.asarray(Image.open(dest).convert("RGB"), dtype=np.float32)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg needed")
def test_a_clip_made_by_hand_is_rendered_and_its_poster_is_the_first_frame(tmp_path):
    import io

    from PIL import Image

    from sharkyclips import config
    from sharkyclips.web import state
    from test_publishing import _client, _idle, _project, _wait

    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)  # what the server's startup does
    config.update(auto_analyze=False, easy_swear_strict=False)  # no Whisper in this test
    project = _project("p11-own-clip", 2)
    try:
        with _client() as c:
            # before it is rendered the card shows the source frame at the clip's start
            r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 15.0, "end": 21.5})
            assert r.status_code == 200, r.text
            out = r.json()
            cid = out["clip_id"]
            assert out["view"]["clips"][0]["id"] == cid  # your own clip comes first on the board
            pre = c.get(f"/api/projects/{project.id}/clips/{cid}/poster.jpg?w=320")
            assert pre.status_code == 200 and pre.headers["content-type"] == "image/jpeg"

            def ready():
                got = c.get(f"/api/easy/projects/{project.id}").json()
                me = next(x for x in got["clips"] if x["id"] == cid)
                return _idle() and me["render"]["status"] == "ready"

            _wait(ready, 300)
            clip = state.load_clips(project)[cid]
            assert clip.get("file")
            path = project.dir / "clips" / clip["file"]
            # same range, same flow: a vertical 9:16 render of 15.0-21.5 s
            info = shortsfmt.probe(path)
            assert info["height"] > info["width"]
            assert abs(float(info.get("duration") or 0) - 6.5) < 1.0
            r = c.get(f"/api/projects/{project.id}/clips/{cid}/poster.jpg?w=320")
            assert r.status_code == 200
            got = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float32)
            want = _first_frame(path, tmp_path / "first.jpg")
            assert got.shape == want.shape
            assert float(np.abs(got - want).mean()) < 6.0  # the real first frame (JPEG noise only)
            # a frame from later in the clip looks different (the test picture moves)
            later = tmp_path / "later.jpg"
            subprocess.run([shutil.which("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-ss", "4", "-i",
                            str(path), "-frames:v", "1", "-vf", "scale=320:-2", str(later)], check=True,
                           capture_output=True)
            other = np.asarray(Image.open(later).convert("RGB"), dtype=np.float32)
            assert float(np.abs(got - other).mean()) > float(np.abs(got - want).mean())
            # too short: refused with the reason
            r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 0.0, "end": 1.0})
            assert r.status_code == 400
            _wait(_idle, 120)
    finally:
        config.update(auto_analyze=None, easy_swear_strict=None)


# ===================================================================== polish leftovers


def test_stuck_uploads_skip_clips_already_out_and_deleted_projects():
    from sharkyclips import publishing as P
    from sharkyclips.web import publishing as WP
    from test_publishing import _project

    P.plan_path().unlink(missing_ok=True)
    project = _project("p11-stuck", 3)
    base = {"attention": True, "error": {"message": "YouTube said no.", "fix": "reconnect", "at": "2026-12-01T10:00:00Z"},
            "meta": {"title": "My clip"}}
    P.put({**P.new_item(project.id, "c01", {}), **base})                       # really stuck
    P.put({**P.new_item(project.id, "c02", {}), **base, "video_id": "abc123"})  # already on YouTube
    P.put({**P.new_item("gone-project", "c01", {}), **base})                   # project deleted on purpose
    P.put({**P.new_item(project.id, "c03", {})})                               # fine
    try:
        items = WP.stuck()
        assert [(x["project_id"], x["clip_id"]) for x in items] == [(project.id, "c01")]
        assert items[0]["fix"] == "reconnect" and items[0]["reason"] == "YouTube said no."
        from test_publishing import _client

        with _client() as c:
            assert len(c.get("/api/library/stuck").json()["items"]) == 1
    finally:
        P.plan_path().unlink(missing_ok=True)


def test_home_health_has_no_upload_badge(monkeypatch):
    from sharkyclips import autopilot, youtube

    monkeypatch.setattr(youtube, "connected", lambda *a, **k: False)
    monkeypatch.setattr(youtube, "signed_out", lambda *a, **k: None)
    h = autopilot.health()
    assert "attention" not in h and "badge" not in h


def test_settings_never_plan_uploads():
    from sharkyclips import config, easy as E

    config.update(easy_upload_when="plan")
    try:
        assert E.settings()["upload_when"] == "now"
    finally:
        config.update(easy_upload_when=None)


def test_instagram_card_knows_when_meta_automation_is_off(monkeypatch):
    from sharkyclips import platforms as PF
    from sharkyclips.web import multipost

    monkeypatch.setattr(PF, "META_AUTOMATION", False)
    assert multipost.accounts()["reels"]["meta_off"] is True


def test_a_clip_made_while_jobs_run_is_rendered_when_they_end(monkeypatch):
    """The titles / swear check of your own clip run first; its render follows when they end, in a
    Pro project too (on_job_finished used to act on Easy projects only)."""
    from sharkyclips import config
    from sharkyclips.web import easy as WE
    from test_publishing import _client, _project

    config.update(auto_analyze=False, easy_swear_strict=False)
    project = _project("p11-own-later", 2)
    asked: list[str] = []
    monkeypatch.setattr(WE, "ensure_renders", lambda p, auto=True, only=None, explicit=False, keep_existing=False:
                        asked.append(only) or [])
    busy = {"on": True}
    monkeypatch.setattr(WE, "pipeline_busy", lambda pid: busy["on"])
    try:
        with _client() as c:
            cid = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 8.0, "end": 14.0}).json()["clip_id"]
        assert asked == []  # a job of the project still runs
        busy["on"] = False
        WE.on_job_finished(SimpleNamespace(project_id=project.id, kind="swearscan", status="done", params={}))
        assert asked == [cid]
        WE.on_job_finished(SimpleNamespace(project_id=project.id, kind="analyze", status="done", params={}))
        assert asked == [cid]  # once
    finally:
        config.update(auto_analyze=None, easy_swear_strict=None)

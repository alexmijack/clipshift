"""1.2.122 "Bleep swears": one switch per clip (card / Edit / bulk), per video (add-video screen) and the Settings
default for NEW videos. Priority clip > video > on. Off = the original voice (no tone, no badge, no pop, no
"couldn't bleep" hold); the captions stay censored. Measured on real renders: the classic 1 kHz tone is in the file
when on, gone when off (and the original sound is heard there), on -> off -> on gives the same sound again, a render
whose picture would not change only mixes the sound again (the picture is copied), and a file made with the other
choice is never shared (the share waits for the new one).

Why the switch: the old "Check swears strictly" (Settings > Advanced) only decides how hard swears are searched;
the bleep itself was fixed on ("profanity": "bleep") and a setting change never touched existing clips.
"""
from __future__ import annotations

import shutil
import subprocess

import numpy as np
import pytest

from sharkyclips import config
from sharkyclips import easy as E
from sharkyclips.clips import ClipOptions, Facecam
from sharkyclips.project import Project, write_json_atomic

FF = shutil.which("ffmpeg")
SECONDS = 8.0
SWEAR = (3.0, 3.5)  # " shit" is said here: the source carries a loud 1500 Hz burst as the "voice" of that word
CAND = {"id": "c01", "rank": 1, "start": 1.0, "end": 7.0, "duration": 6.0, "peak": 3.2,
        "reasons": [{"t": 3.2, "code": "loudness_spike", "strength": 1}], "text": "what shit is this"}


def _project(root, pid: str = "bsw") -> Project:
    d = root / pid
    d.mkdir(parents=True)
    a, b = SWEAR
    expr = f"0.05*sin(2*PI*300*t)+0.6*between(t\\,{a}\\,{b})*sin(2*PI*1500*t)"
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size=320x180:rate=30:duration={SECONDS}", "-f", "lavfi", "-i",
                    f"aevalsrc={expr}:s=48000:d={SECONDS}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "source.mp4")],
                   check=True, capture_output=True)
    write_json_atomic(d / "meta.json", {"title": "bleep switch", "duration": SECONDS, "width": 320, "height": 180,
                                        "fps": 30, "audio_codec": "aac", "mode": "gaming"})
    words = [{"start": 1.6, "end": 2.0, "word": " what", "probability": 0.9},
             {"start": a, "end": b, "word": " shit", "probability": 0.95},
             {"start": 4.0, "end": 4.4, "word": " is", "probability": 0.9},
             {"start": 4.5, "end": 4.9, "word": " this", "probability": 0.9}]
    write_json_atomic(d / "transcript.json", {"language": "en", "created_at": "t",
                                              "segments": [{"start": 1.5, "end": 5.0, "words": words}]})
    return Project(pid, d)


def _render(project: Project, opts: dict, out):
    from sharkyclips import clips

    o = ClipOptions.from_dict({"hook": False, "cuts": "off", "graphics": "off", "swear_strict": "normal", **opts})
    return clips.render_clip(project, dict(CAND), o, Facecam(0.7, 0.7, 0.25, 0.25, "manual"), out)


def _sound(path, a: float, b: float) -> np.ndarray:
    from sharkyclips.voices import tracks

    return tracks.read_track(path, 0, a, b)


def _band(x: np.ndarray, hz: float) -> float:
    from sharkyclips.voices import swearscan

    return swearscan.tone_share(x, hz)


# the swear in the clip's own time (the clip starts at 1.0 s, no cuts, no hook)
AT = (SWEAR[0] - 1.0 + 0.1, SWEAR[1] - 1.0 - 0.1)


@pytest.mark.requires_ffmpeg
def test_on_bleeps_off_keeps_the_original_voice_and_on_again_is_the_same(tmp_path):
    project = _project(tmp_path)
    on1, off, on2 = tmp_path / "on1.mp4", tmp_path / "off.mp4", tmp_path / "on2.mp4"
    r1 = _render(project, {}, on1)
    r2 = _render(project, E.bleep_options(False), off)
    r3 = _render(project, {}, on2)
    x1, x0, x2 = _sound(on1, *AT), _sound(off, *AT), _sound(on2, *AT)
    # on: the 1 kHz bleep tone covers the word, the word's own sound is gone
    assert _band(x1, 1000) > 0.25 and _band(x1, 1500) < 0.1
    # off: no tone, the original sound of the word is heard
    assert _band(x0, 1000) < 0.05 and _band(x0, 1500) > 0.5
    # on -> off -> on: the same sound as the first time
    assert _band(x2, 1000) > 0.25 and abs(_band(x2, 1000) - _band(x1, 1000)) < 0.05
    n = min(len(x1), len(x2))
    assert float(np.sqrt(np.mean((x1[:n] - x2[:n]) ** 2))) < 0.02
    # off: no bleep counted, no re-listen report, nothing that would hold an upload
    assert r1.info.get("bleeps", 0) >= 1 and r3.info.get("bleeps", 0) >= 1
    assert r2.info.get("bleeps", 0) == 0 and "bleep_report" not in r2.info
    # elsewhere in the clip both files sound the same (only the swear differs)
    assert abs(_band(_sound(on1, 0.2, 1.4), 300) - _band(_sound(off, 0.2, 1.4), 300)) < 0.05


def test_off_keeps_the_captions_censored_without_badge_or_pop(tmp_path):
    from sharkyclips import clips
    from sharkyclips.edit import plan

    class P:
        dir = tmp_path
        audio_path = tmp_path / "none.wav"
        cache_dir = tmp_path / "cache"
        transcript_path = tmp_path / "none.json"

        def load_meta(self):
            return {"mode": "gaming"}

    words = [{"start": 10.2, "end": 10.6, "word": "Hello"}, {"start": 10.7, "end": 11.0, "word": "shit!"}]
    for on in (True, False):
        o = ClipOptions.from_dict(E.bleep_options(on))
        p = plan.build(P(), {"id": "c01", "start": 10.0, "end": 12.0, "reasons": []}, o, vertical=True, fps=30,
                       words=[dict(w) for w in words], lang="en")
        shown = [w["word"] for w in p.out_words()]
        assert shown[1] != "shit!" and shown[1].startswith(("s", "*"))  # censored both ways
        ass = clips.build_ass(p.out_words(), 2.0, o, "split", "en", "", bleep_marks=p.bleeps)
        assert bool(p.bleeps) is on and bool(p.bleep_src) is on
        assert ("bleepicon" in ass and "#@!" in ass) is on  # the badge only with the bleep
        assert ("\\fscx128" in ass) is on  # the pop only with the bleep


def test_off_never_holds_an_upload_and_skips_the_relisten():
    from sharkyclips.edit import bleepcheck
    from sharkyclips.clips import OutputSpec

    assert bleepcheck.applies(ClipOptions.from_dict({}), OutputSpec())
    assert not bleepcheck.applies(ClipOptions.from_dict(E.bleep_options(False)), OutputSpec())
    assert bleepcheck.inputs_fingerprint(None, {}, E.bleep_options(False)).endswith(":sound-off")
    assert ClipOptions.from_dict({}).bleep_audio is True  # old clips: rendered with the bleep, as before


@pytest.mark.requires_ffmpeg
def test_same_picture_only_mixes_the_sound_again(tmp_path):
    """No badge and no pop (Pro choices): switching the bleep changes only the sound -> the picture is copied."""
    from sharkyclips.clips import REUSE_VIDEO

    project = _project(tmp_path)
    quiet = {"bleep_icon": False, "bleep_visual": False}
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    ra = _render(project, quiet, a)
    assert ra.info.get("video_fp") and not ra.info.get("audio_only")
    tok = REUSE_VIDEO.set({"path": str(a), "video_fp": ra.info["video_fp"]})
    try:
        rb = _render(project, {**quiet, **E.bleep_options(False)}, b)
    finally:
        REUSE_VIDEO.reset(tok)
    assert rb.info.get("audio_only") is True and rb.info["video_fp"] == ra.info["video_fp"]
    assert _band(_sound(b, *AT), 1500) > 0.5 and _band(_sound(a, *AT), 1000) > 0.25
    # with the default badge the picture changes: a full render, never a copied picture
    c, d2 = tmp_path / "c.mp4", tmp_path / "d.mp4"
    rc = _render(project, {}, c)
    tok = REUSE_VIDEO.set({"path": str(c), "video_fp": rc.info["video_fp"]})
    try:
        rd = _render(project, E.bleep_options(False), d2)
    finally:
        REUSE_VIDEO.reset(tok)
    assert not rd.info.get("audio_only") and rd.info["video_fp"] != rc.info["video_fp"]


# ===================================================================== priority, settings, persistence


def test_priority_clip_over_video_over_on():
    data = {"clips": {}, "bleep": None}
    assert E.bleep_on(data, "c01") is True  # a project from before the switch: as before
    data["bleep"] = False
    assert E.bleep_on(data, "c01") is False  # the video's choice
    data["clips"]["c01"] = {"bleep": True}
    assert E.bleep_on(data, "c01") is True and E.bleep_on(data, "c02") is False  # the clip's own choice wins
    data["bleep"] = True
    data["clips"]["c02"] = {"bleep": False}
    assert E.bleep_on(data, "c02") is False


def test_settings_decide_only_new_videos_and_survive_a_restart(tmp_path, monkeypatch):
    from sharkyclips.web import easy as WE

    old = config.get("easy_bleep")
    try:
        assert E.settings()["bleep"] is True  # on by default
        E.save_settings({"bleep": False})
        assert config.load().get("easy_bleep") is False  # written to config.json (kept after a restart)
        monkeypatch.setattr(config, "_cache", None, raising=False)
        assert E.settings()["bleep"] is False

        made = []
        for pid, params in (("new-default", {}), ("new-picked", {"bleep": True})):
            d = tmp_path / pid
            d.mkdir()
            write_json_atomic(d / "meta.json", {"title": pid, "mode": "gaming"})
            made.append(Project(pid, d))

            class J:
                project_id = pid

            J.params = params
            monkeypatch.setattr("sharkyclips.project.get_project", lambda _pid, p=made[-1]: p)
            monkeypatch.setattr("sharkyclips.web.live.on_imported", lambda *a, **k: None)
            WE._mark_import(J())
        assert E.load(made[0])["bleep"] is False  # Settings at import time
        assert E.load(made[1])["bleep"] is True  # the add-video screen's choice
        E.save_settings({"bleep": True})
        assert E.load(made[0])["bleep"] is False  # a later Settings change never touches an existing video
    finally:
        config.update(easy_bleep=old)


def test_long_video_follows_the_video_switch(tmp_path):
    from sharkyclips import longedit, longsound

    d = tmp_path / "lv"
    d.mkdir()
    write_json_atomic(d / "meta.json", {"title": "lv", "mode": "gaming"})
    project = Project("lv", d)
    assert longsound.options(project).bleep_audio is True  # an old project: bleeped as before
    E.save(project, bleep=False)
    assert longsound.options(project).bleep_audio is False
    plan = {"fps": 30, "segments": [{"fa": 0, "fb": 300, "dip_in": False, "dip_out": False}]}
    assert longedit.digest(plan) != longedit.digest({**plan, "bleep": False})  # a new long file, the old one stays


# ===================================================================== the real app: clip, bulk, shared, share waits

from test_publishing import _client, _idle, _wait, cfg  # noqa: E402,F401 - fixtures


def _app_project(pid: str) -> Project:
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    project = _project(config.workspace_dir(), pid)
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(d / "source.mp4"), "-ac", "1", "-ar",
                    "16000", str(d / "audio.wav")], check=True, capture_output=True)
    cands = []
    for i, (s, e) in enumerate(((1.0, 7.0), (0.2, 2.8), (4.2, 7.8))):  # only c01 holds the swear
        cands.append({"id": f"c{i + 1:02d}", "rank": i + 1, "start": s, "end": e, "duration": round(e - s, 2),
                      "peak": s + 1.0, "score": 0.9 - i * 0.1, "text": f"clip {i + 1}",
                      "reasons": [{"code": "loudness_spike", "t": s + 1.0, "strength": 1}],
                      "publish": {"available": True, "viral_score": 80 - i, "viral_label": "high",
                                  "titles": [f"Play {i + 1}"], "hashtags": ["#gaming"], "language": "en"}})
    write_json_atomic(d / "highlights.json", {"created_at": "2026-12-01T00:00:00+00:00", "candidates": cands})
    write_json_atomic(d / "review.json", {"highlights_created_at": "2026-12-01T00:00:00+00:00",
                                          "accepted": [c["id"] for c in cands]})
    E.save(project, easy=True, created_at="2026-12-01T00:00:00+00:00", notified_for="2026-12-01T00:00:00+00:00")
    return project


@pytest.fixture
def app_env(monkeypatch, cfg):  # noqa: F811
    from sharkyclips.web import app as A
    from sharkyclips.web import easy as WE

    WE.install(A.jobs)
    config.update(auto_analyze=False, easy_swear_strict=False)
    monkeypatch.setattr(A, "llm_available", lambda: False)
    yield
    _wait(_idle, 300)
    config.update(auto_analyze=None, easy_swear_strict=None)
    for d in config.workspace_dir().glob("bsw-*"):
        shutil.rmtree(d, ignore_errors=True)


def _clip(project: Project, cid: str) -> dict:
    from sharkyclips.web import state

    return state.load_clips(project)[cid]


@pytest.mark.requires_ffmpeg
def test_switch_on_one_clip_bulk_and_shared_in_the_real_app(app_env):
    import hashlib

    from sharkyclips.web import easy as WE
    from sharkyclips.web import multipost as M
    from sharkyclips.web import share, state

    project = _app_project("bsw-app")
    with _client() as client:
        _run_app_steps(project, client, hashlib, WE, M, share, state)


def _run_app_steps(project, _client, hashlib, WE, M, share, state) -> None:
    WE.ensure_renders(project, auto=False, explicit=True)
    _wait(lambda: _idle() and len(state.load_clips(project)) == 3, 600)
    f1 = project.dir / "clips" / _clip(project, "c01")["file"]
    assert _band(_sound(f1, *AT), 1000) > 0.25  # bleeped by default
    sha2 = hashlib.sha256((project.dir / "clips" / _clip(project, "c02")["file"]).read_bytes()).hexdigest()
    assert all(c["bleep"] for c in share.board(project)["clips"])

    # one tap on c01: off. Right away the old file is never shared (rendering / stale), the download refuses
    r = _client.post(f"/api/easy/clips/{project.id}/c01/edit", json={"bleep": False})
    assert r.status_code == 200, r.text
    assert E.clip_prefs(E.load(project), "c01")["bleep"] is False
    assert M._source_info(project, "c01")["kind"] in ("rendering", "export")
    step, why = WE.clip_step(project, WE._app()._cand(project, "c01"))
    assert step == "wait"
    from sharkyclips.errors import ClipShiftError

    with pytest.raises(ClipShiftError):
        WE.download(project, "c01")
    _wait(lambda: _idle() and _clip(project, "c01").get("options", {}).get("bleep_audio") is False, 600)
    f1 = project.dir / "clips" / _clip(project, "c01")["file"]
    x = _sound(f1, *AT)
    assert _band(x, 1000) < 0.05 and _band(x, 1500) > 0.5  # the original voice
    assert M._source_info(project, "c01")["kind"] == "clip"  # the new file is the one that goes out
    assert not state.bleep_hold(project, "c01")
    # the other clips were never touched
    assert hashlib.sha256((project.dir / "clips" / _clip(project, "c02")["file"]).read_bytes()).hexdigest() == sha2

    # bulk "Bleeps on" for c01 + c02: only c01 really changes
    r = _client.post(f"/api/easy/projects/{project.id}/bleep", json={"clip_ids": ["c01", "c02"], "on": True})
    assert r.status_code == 200 and r.json() == {"changed": ["c01"], "shared": []}
    _wait(lambda: _idle() and _clip(project, "c01").get("options", {}).get("bleep_audio") is not False, 600)
    assert _band(_sound(project.dir / "clips" / _clip(project, "c01")["file"], *AT), 1000) > 0.25

    # a shared clip: only the file on this computer changes, nothing is posted again
    state.save_upload(project, "c03", {"video_id": "abc123def45", "url": "https://youtu.be/abc123def45",
                                       "uploaded_at": state.now_iso()})
    uploads_before = [j.id for j in WE._app().jobs.for_project(project.id) if j.kind in ("upload", "platform_upload")]
    r = _client.post(f"/api/easy/projects/{project.id}/bleep", json={"clip_ids": ["c03"], "on": False})
    assert r.json() == {"changed": ["c03"], "shared": ["c03"]}
    _wait(lambda: _idle() and _clip(project, "c03").get("options", {}).get("bleep_audio") is False, 600)
    uploads_after = [j.id for j in WE._app().jobs.for_project(project.id) if j.kind in ("upload", "platform_upload")]
    assert uploads_after == uploads_before
    assert [c["bleep"] for c in share.board(project)["clips"] if c["id"] == "c03"] == [False]


@pytest.mark.requires_ffmpeg
def test_clips_tab_download_and_full_tools_render_follow_the_switch(app_env):
    """Review findings: the Clips tab download handed out the old-sound file; the full tools' Render ignored the switch."""
    from sharkyclips.web import app as A
    from sharkyclips.web import easy as WE
    from sharkyclips.web import state

    project = _app_project("bsw-pro")
    with _client() as client:
        WE.ensure_renders(project, auto=False, explicit=True, only="c01")
        _wait(lambda: _idle() and "c01" in state.load_clips(project), 600)
        E.set_clip_prefs(project, "c01", bleep=False)
        url = f"/api/projects/{project.id}/clips/c01/video"
        assert client.get(url).status_code == 200  # watching it here is fine
        assert client.get(url, params={"download": "true"}).status_code >= 400  # handing it out is not
        _wait(lambda: _idle() and _clip(project, "c01").get("options", {}).get("bleep_audio") is False, 600)
        assert client.get(url, params={"download": "true"}).status_code == 200
        # the full tools: their Render uses the review options, the clip's switch still decides
        E.save(project, easy=False)
        E.set_clip_prefs(project, "c01", bleep=True)
        hl = state.load_highlights(project)
        review = state.load_review(project, hl)
        cand = next(c for c in hl["candidates"] if c["id"] == "c01")
        assert not A._render_is_current(_clip(project, "c01"), cand, dict(review["options"]), "", review, project)
        A.submit_render_clip(project.id, "c01", dict(review["options"]))
        _wait(lambda: _idle() and _clip(project, "c01").get("options", {}).get("bleep_audio") is True, 600)
        assert _band(_sound(project.dir / "clips" / _clip(project, "c01")["file"], *AT), 1000) > 0.25


@pytest.mark.requires_ffmpeg
def test_a_file_made_for_posting_by_hand_is_never_offered_after_a_flip(app_env, monkeypatch):
    """Security review: a hand / Helper post prepared under the old choice ("ready", an open Helper task) kept the old
    file; a flip now sends it back to "not started" (the next Share makes a new file) and cancels the Helper task.
    Bad values never switch bleeps off; unknown states make a fresh export; a remake that keeps failing is asked for
    a few times only (the upload still waits)."""
    from sharkyclips import platforms as PF
    from sharkyclips.web import assist_api as AA
    from sharkyclips.web import multipost as M
    from sharkyclips.web import publishing as PUB

    project = _app_project("bsw-hand")
    old = project.dir / "exports" / "c02-tiktok.mp4"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"old sound")
    PF.record(project, "c02", "tiktok", mode="assist", status="ready", file=str(old), folder=str(old.parent))
    PF.record(project, "c02", "reels", mode="semi", status="published", file=str(old))  # already out: kept
    task = AA._new(project, "c02", "tiktok", old, {"caption": "x"})
    assert M.handoff(project, "c02", ["tiktok"])["platforms"]["tiktok"]["file"] == str(old)
    with _client() as client:
        bad = client.post(f"/api/easy/clips/{project.id}/c02/edit", json={"bleep": "false"})
        assert bad.status_code >= 400 and E.bleep_on(E.load(project), "c02") is True
        bad = client.post(f"/api/easy/projects/{project.id}/bleep", json={"clip_ids": ["c02"]})
        assert bad.status_code >= 400 and E.bleep_on(E.load(project), "c02") is True  # no "on": nothing turns off
        r = client.post(f"/api/easy/clips/{project.id}/c02/edit", json={"bleep": False})
        assert r.status_code == 200, r.text
    h = M.handoff(project, "c02", ["tiktok", "reels"])["platforms"]
    assert h["tiktok"]["status"] == "idle" and h["tiktok"]["file"] is None
    assert h["reels"]["status"] == "published"  # a post already made stays as it is
    assert AA.get(task["id"])["state"] == "cancelled"

    # can't tell whether the file has the right sound: a fresh export, never the file
    def broken(*a, **k):
        raise RuntimeError("unreadable")

    monkeypatch.setattr("sharkyclips.web.easy.bleep_stale", broken)
    assert M._clip_outdated(project, "c02", {"file": "x.mp4"}) is True
    monkeypatch.undo()

    # the deferred YouTube upload: the remake is asked for at most REMAKE_TRIES times, the upload keeps waiting
    calls = []
    monkeypatch.setattr("sharkyclips.web.easy.bleep_stale", lambda *a, **k: True)
    monkeypatch.setattr("sharkyclips.web.easy.ensure_renders", lambda *a, **k: calls.append(1))
    monkeypatch.setattr("sharkyclips.web.easy._render_jobs", lambda pid: {})
    PUB._REMAKES.clear()
    assert all(PUB._bleep_remaking(project.id, "c02") for _ in range(6))
    assert len(calls) == PUB.REMAKE_TRIES

"""1.2.85: the manual clip flow, end to end on the server.

video -> Manual clip -> a range (5 s .. 180 s, checked by the server, never only the UI) -> the AI writes
the texts (the 1.2.84 title system) or you do -> every field editable, typed texts stay as typed (only
swears masked, platform limits told, never cut quietly) -> the same render (captions, bleeps, layout,
poster = its first frame) -> the same share board -> (fake) YouTube -> Upload history; a double click
never makes two clips or two uploads.

Edge cases: 4.9 s / 180.1 s refused and 5 s / 180 s taken (helper and API), a deleted source video,
a video shorter than 5 s, a video without sound, the very start and end of the video, overlapping
clips, the AI off, a typed title kept, Turkish letters, frame-accurate cuts (±1 frame, measured).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading

import numpy as np
import pytest

from sharkyclips import config, shortsfmt
from sharkyclips.project import write_json_atomic
from test_publishing import _client, _drive, _idle, _project, _wait, cfg, yt  # noqa: F401 - fixtures

FF = shutil.which("ffmpeg")
needs_ff = pytest.mark.skipif(not FF, reason="ffmpeg needed")


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """No AI, no Whisper; every project made here is removed afterwards."""
    from sharkyclips.web import app as A

    before = set(config.workspace_dir().iterdir())
    config.update(auto_analyze=False, easy_swear_strict=False)
    monkeypatch.setattr(A, "llm_available", lambda: False)
    yield
    _wait(_idle, 300)  # slow CI runners (macOS VideoToolbox) finish the background renders later
    config.update(auto_analyze=None, easy_swear_strict=None)
    for d in set(config.workspace_dir().iterdir()) - before:
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


def _long(pid: str, seconds: float = 400.0):
    project = _project(pid, 2)
    meta = json.loads((project.dir / "meta.json").read_text())
    write_json_atomic(project.dir / "meta.json", {**meta, "duration": seconds})
    return project


def _new(c, project, start, end, **kw):
    return c.post(f"/api/easy/projects/{project.id}/clips", json={"start": start, "end": end, **kw})


# ===================================================================== limits (one place, server-checked)


def test_the_limits_are_one_place_and_exact_at_the_edges():
    from sharkyclips.errors import ClipShiftError

    lim = shortsfmt.clip_limits()
    assert (lim["min_s"], lim["max_s"]) == (5.0, 180.0)
    assert shortsfmt.check_range(10, 15, 400) == (10.0, 15.0)  # 5 s exactly
    assert shortsfmt.check_range(10, 190, 400) == (10.0, 190.0)  # 180 s exactly
    for a, b, code in ((10, 14.9, "too_short"), (10, 190.1, "too_long"), (0, 0, "too_short"),
                       ("x", 5, "bad_range"), (float("nan"), 20, "bad_range"), (0, float("inf"), "bad_range")):
        with pytest.raises(ClipShiftError) as err:
            shortsfmt.check_range(a, b, 400)
        assert err.value.code == code, (a, b)
    assert shortsfmt.check_range(30, 20, 400) == (20.0, 30.0)  # swapped ends are fine
    assert shortsfmt.check_range(395, 410, 400) == (395.0, 400.0)  # never past the end of the video
    with pytest.raises(ClipShiftError) as err:
        shortsfmt.check_range(0, 3, 3.0)
    assert err.value.code == "video_too_short" and "3.0 seconds" in str(err.value)


def test_the_api_refuses_every_range_outside_the_limits():
    project = _long("mc-limits")
    with _client() as c:
        for start, end in ((10, 14.9), (10, 190.1), (10, 10), (-50, 2), (399, 500), (0, 1e9)):
            r = _new(c, project, start, end)
            assert r.status_code == 400, (start, end, r.text)
            assert r.json()["code"] in ("too_short", "too_long"), r.json()
        for bad in ({"start": "soon", "end": 20}, {"start": 5}, {}, {"start": None, "end": None}):
            r = c.post(f"/api/easy/projects/{project.id}/clips", json=bad)
            assert r.status_code == 400 and r.json()["code"] == "bad_range", (bad, r.text)
        assert not (project.dir / "manual.json").is_file() or not json.loads((project.dir / "manual.json").read_text())["clips"]
        ok5 = _new(c, project, 10, 15)
        ok180 = _new(c, project, 100, 280)
        assert ok5.status_code == 200 and ok180.status_code == 200, (ok5.text, ok180.text)
        # the trim timeline of the same clip is held to the same limits
        cid = ok5.json()["clip_id"]
        assert c.post(f"/api/easy/clips/{project.id}/{cid}/edit", json={"start": 10, "end": 14.9}).status_code == 400
        assert c.post(f"/api/easy/clips/{project.id}/{cid}/edit", json={"start": 10, "end": 190.1}).json()["code"] == "too_long"
        assert c.post(f"/api/easy/clips/{project.id}/{cid}/edit", json={"start": 10, "end": 190}).status_code == 200
        # what the UI is told: the same numbers
        assert c.get("/api/meta").json()["clip_limits"]["min_s"] == 5.0


def test_a_video_shorter_than_the_minimum_says_so():
    project = _long("mc-short-video", 3.0)
    with _client() as c:
        r = _new(c, project, 0, 3)
        assert r.status_code == 400 and r.json()["code"] == "video_too_short"
        assert "3.0 seconds" in r.json()["error"]


# ===================================================================== the source video is gone


def test_a_deleted_source_never_breaks_the_flow():
    project = _long("mc-no-source")
    with _client() as c:
        (project.dir / "source.mp4").unlink()
        meta = json.loads((project.dir / "meta.json").read_text())
        write_json_atomic(project.dir / "meta.json", {**meta, "space_freed_at": "2026-12-04T10:00:00+00:00"})
        r = _new(c, project, 10, 20)
        assert r.status_code == 400 and r.json()["code"] == "no_source"
        assert "source video was deleted" in r.json()["error"]
        detail = c.get(f"/api/projects/{project.id}").json()
        assert detail["has_source"] is False and detail["source_freed"] is True
        board = c.get(f"/api/share/{project.id}").json()
        assert board["has_source"] is False and board["source_freed"] is True
        assert len(board["clips"]) == 2  # the clips made before stay
        # not deleted, only not there yet (still downloading): another message
        write_json_atomic(project.dir / "meta.json", meta)
        r = _new(c, project, 10, 20)
        assert r.status_code == 400 and "isn't here yet" in r.json()["error"]


# ===================================================================== several clips, overlaps, start / end


def test_many_clips_from_one_video_may_overlap_and_touch_both_ends():
    project = _long("mc-many", 24.0)
    with _client() as c:
        ids = []
        for start, end in ((0, 5), (19, 24), (2, 9), (3, 12)):  # the very start, the very end, overlaps
            r = _new(c, project, start, end, texts="own")
            assert r.status_code == 200, r.text
            ids.append(r.json()["clip_id"])
        assert ids == ["m01", "m02", "m03", "m04"]
        board = c.get(f"/api/share/{project.id}").json()
        mine = {x["id"]: x for x in board["clips"] if x.get("manual")}
        assert set(mine) == set(ids)
        assert (mine["m01"]["start"], mine["m01"]["end"]) == (0.0, 5.0)
        assert (mine["m02"]["start"], mine["m02"]["end"]) == (19.0, 24.0)
        assert all(x["viral_score"] is None for x in mine.values())  # no score on a clip made by hand
        auto = [x for x in board["clips"] if not x.get("manual")]
        assert auto and all(not x["manual"] for x in auto)


# ===================================================================== double click


def test_a_double_click_never_makes_two_clips():
    project = _long("mc-double")
    with _client() as c:
        a = _new(c, project, 30, 45, nonce="n1").json()
        b = _new(c, project, 30, 45, nonce="n1").json()
        assert a["clip_id"] == b["clip_id"] and b["repeat"] is True
        # the same range again at once (no nonce): a double click as well
        d = _new(c, project, 30, 45).json()
        assert d["clip_id"] == a["clip_id"] and d["repeat"]
        # two requests at the same moment
        out = []

        def go():
            with _client() as c2:
                out.append(_new(c2, project, 60, 75, nonce="n2").json()["clip_id"])

        ts = [threading.Thread(target=go) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert len(set(out)) == 1, out
        clips = json.loads((project.dir / "manual.json").read_text())["clips"]
        assert len(clips) == 2
        # a different range is a new clip, also right away
        assert _new(c, project, 30, 46).json()["clip_id"] not in (a["clip_id"], out[0])


# ===================================================================== the texts: AI, own, AI off


def test_ai_off_gives_empty_editable_fields_and_a_reason(monkeypatch):
    project = _long("mc-ai-off")
    with _client() as c:
        r = _new(c, project, 50, 70).json()  # texts "ai" is the default
        assert r["ai"]["state"] == "unavailable" and "AI" in r["ai"]["message"]
        cid = r["clip_id"]
        v = c.get(f"/api/publish/{project.id}/{cid}").json()
        y = v["drafts"]["youtube"]
        assert (y["title"], y["description"], y["hashtags"], y["tags"]) == ("", "", [], [])  # never the raw words
        assert any(p["code"] == "title_empty" for p in v["problems"])  # sharing asks for a title
        board = c.get(f"/api/share/{project.id}").json()
        assert next(x for x in board["clips"] if x["id"] == cid)["title"] == ""
        # "Let the AI write" later, still without the AI: told, nothing breaks
        w = c.post(f"/api/easy/clips/{project.id}/{cid}/write").json()
        assert w["ai"]["state"] == "unavailable" and w["job"] is None


def _kacirmis(title: str) -> bool:
    """1.2.104: the form (ALL CAPS or not) is drawn per title from the channel / language style."""
    return "KAÇIRMIŞ" in title or "kaçırmış" in title


def test_let_the_ai_write_runs_the_title_system_for_that_clip_only(monkeypatch):
    from sharkyclips.web import app as A

    asked = []

    class _J:
        def __init__(self, n):
            self.id = f"job{n}"

        def to_dict(self):
            return {"id": self.id, "kind": "analyze"}

    def fake_submit(pid, lang=None, force=False, ranks=None, meta_only=False, **_):
        asked.append({"ranks": ranks, "force": force, "meta_only": meta_only})
        return _J(len(asked))

    monkeypatch.setattr(A, "llm_available", lambda: True)
    monkeypatch.setattr(A, "submit_analyze", fake_submit)
    project = _long("mc-ai-on")
    with _client() as c:
        r = _new(c, project, 50, 70).json()
        cid = r["clip_id"]
        assert r["ai"] == {"state": "writing", "job": "job1"}
        rank = next(x for x in json.loads((project.dir / "highlights.json").read_text())["candidates"] if x["id"] == cid)["rank"]
        assert asked == [{"ranks": [rank], "force": False, "meta_only": False}]
        # what the 1.2.84 system writes lands in the fields (title, description, hashtags, tags)
        hl = json.loads((project.dir / "highlights.json").read_text())
        for x in hl["candidates"]:
            if x["id"] == cid:
                x["publish"] = {"titles": ["BU ANI KAÇIRMIŞ 😱"], "description": "Kaçan an.", "hashtags": ["#kanal", "#deltaforce"],
                                "tags": ["delta force", "clutch"], "language": "tr", "available": True}
        write_json_atomic(project.dir / "highlights.json", hl)
        y = c.get(f"/api/publish/{project.id}/{cid}").json()["drafts"]["youtube"]
        assert _kacirmis(y["title"]) and y["description"] == "Kaçan an." and "delta force" in y["tags"]
        # you changed it; "Write again" forgets your text and asks the AI once more (texts only)
        c.put(f"/api/publish/{project.id}/{cid}", json={"drafts": {"youtube": {"title": "benim"}}})
        w = c.post(f"/api/easy/clips/{project.id}/{cid}/write").json()
        assert w["ai"]["state"] == "writing" and asked[-1] == {"ranks": [rank], "force": True, "meta_only": True}
        assert _kacirmis(c.get(f"/api/publish/{project.id}/{cid}").json()["drafts"]["youtube"]["title"])


def test_own_texts_start_empty_and_stay_as_typed():
    project = _long("mc-own")
    with _client() as c:
        r = _new(c, project, 80, 100, texts="own").json()
        cid = r["clip_id"]
        assert r["ai"]["state"] == "off"
        assert c.get(f"/api/publish/{project.id}/{cid}").json()["drafts"]["youtube"]["title"] == ""
        # an AI text written later (a re-analysis) never replaces your own
        hl = json.loads((project.dir / "highlights.json").read_text())
        for x in hl["candidates"]:
            if x["id"] == cid:
                x["publish"] = {"titles": ["AI TITLE"], "description": "ai", "hashtags": ["#x"], "language": "en"}
        write_json_atomic(project.dir / "highlights.json", hl)
        assert c.get(f"/api/publish/{project.id}/{cid}").json()["drafts"]["youtube"]["title"] == ""
        typed = "çılgın an: ĞÜŞİÖÇ ğüşıöç — 'aynen' böyle kalsın, küçük harf & emoji 🦈"
        tags = ["delta force", "kaçan an", "ığdır"]
        v = c.put(f"/api/publish/{project.id}/{cid}", json={"drafts": {"youtube": {
            "title": typed, "description": "kendi açıklamam\nikinci satır", "hashtags": ["benimkanal", "dfm"], "tags": tags}}}).json()
        y = v["drafts"]["youtube"]
        assert y["title"] == typed  # no editor, no capitals, no emoji added, Turkish letters intact
        assert y["description"] == "kendi açıklamam\nikinci satır" and y["hashtags"] == ["benimkanal", "dfm"] and y["tags"] == tags
        assert not [p for p in v["problems"] if p["platform"] == "youtube" and p["code"] != "not_connected"]
        assert c.get(f"/api/share/{project.id}").json()["clips"][0]["title"] == typed
        # a swear in your own text is hidden; nothing else changes
        v = c.put(f"/api/publish/{project.id}/{cid}", json={"drafts": {"youtube": {"title": "what the fuck was that"}}}).json()
        assert "fuck" not in v["drafts"]["youtube"]["title"] and v["drafts"]["youtube"]["title"].startswith("what the ")
        # over the platform limit: told, never cut quietly
        long_title = "ç" * 130
        v = c.put(f"/api/publish/{project.id}/{cid}", json={"drafts": {"youtube": {"title": long_title, "tags": ["x" * 90] * 6}}}).json()
        assert v["drafts"]["youtube"]["title"] == long_title
        codes = {p["code"]: p["params"] for p in v["problems"] if p["platform"] == "youtube"}
        assert codes["title_too_long"]["n"] == 130 and codes["tags_too_long"]["max"] == 500
        # many tags WRITTEN for a clip (not typed) never block the share: they are fitted to the limit, as always
        other = _project("mc-tags", 1)
        hl = json.loads((other.dir / "highlights.json").read_text())
        hl["candidates"][0]["publish"] = {"titles": ["A title"], "description": "d", "hashtags": ["#x"],
                                          "tags": [f"a much longer tag number {i}" for i in range(60)], "language": "en"}
        write_json_atomic(other.dir / "highlights.json", hl)
        cid0 = hl["candidates"][0]["id"]
        v = c.get(f"/api/publish/{other.id}/{cid0}").json()
        assert len(v["drafts"]["youtube"]["tags"]) > 10  # fitted to YouTube's limit, never a reason to stop
        assert not [p for p in v["problems"] if p["code"] == "tags_too_long"], v["problems"]


def test_tags_length_counts_like_youtube():
    from sharkyclips.web.multipost import tags_length

    assert tags_length(["a", "bc"]) == 4  # a,bc
    assert tags_length(["delta force"]) == 13  # "delta force" with its quotes
    assert tags_length([]) == 0


# ===================================================================== render: frame accuracy, poster, no sound


def _coded_video(path, seconds: float, fps: int = 30, audio: bool = True, size=(640, 360)) -> None:
    """Every frame carries its own number in three big grey blocks (base 8, robust to compression),
    stacked in the middle column (what a 9:16 crop keeps). One keyframe every 250 frames: a cut that
    snapped to a keyframe would be seconds off."""
    w, h = size
    n = int(seconds * fps)
    frames = np.zeros((n, h, w, 3), np.uint8)
    frames[:] = 40
    bh = h // 3
    for i in range(n):
        for k, d in enumerate(((i // 64) % 8, (i // 8) % 8, i % 8)):
            frames[i, k * bh + 6:(k + 1) * bh - 6, w // 2 - 50:w // 2 + 50] = 16 + d * 32
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps), "-i", "-"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-g", "250", "-keyint_min", "250", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", "-crf", "12"]
    cmd += ["-c:a", "aac", "-shortest"] if audio else ["-an"]
    subprocess.run([*cmd, str(path)], input=frames.tobytes(), check=True, capture_output=True)


def _frame_no(img: np.ndarray) -> int:
    """The number a frame carries (read in the middle column, three blocks top to bottom)."""
    h, w = img.shape[:2]
    gray = img.mean(axis=2)
    col = gray[:, w // 2 - 4:w // 2 + 4].mean(axis=1)
    # the sharp picture: the rows where a column beside the blocks shows its flat grey (40); with the
    # "fit" layout that is a band in the middle (blurred copy above / below), with "crop" all of it
    side = np.abs(gray[:, int(w * 0.12)] - 40) < 8
    best, run, top = (0, 0), 0, 0
    for y, ok in enumerate(side):
        run = run + 1 if ok else 0
        if run == 1:
            top = y
        if run > best[1] - best[0]:
            best = (top, y + 1)
    a, b = best if best[1] - best[0] > h // 6 else (0, h)
    vals = [col[int(a + (b - a) * f)] for f in (1 / 6, 1 / 2, 5 / 6)]
    d = [int(round((v - 16) / 32)) for v in vals]
    d = [min(7, max(0, x)) for x in d]
    return d[0] * 64 + d[1] * 8 + d[2]


def _first_frame(path, dest):
    from PIL import Image

    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(path), "-frames:v", "1", str(dest)],
                   check=True, capture_output=True)
    return np.asarray(Image.open(dest).convert("RGB"), dtype=np.float32)


def _coded_project(pid: str, seconds: float, audio: bool):
    from sharkyclips.project import Project

    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    _coded_video(d / "source.mp4", seconds, audio=audio)
    write_json_atomic(d / "meta.json", {"title": f"Stream {pid}", "duration": seconds, "width": 640, "height": 360,
                                        "fps": 30, "audio_codec": "aac" if audio else None, "mode": "gaming"})
    write_json_atomic(d / "transcript.json", {"language": "en", "segments": []})
    write_json_atomic(d / "highlights.json", {"created_at": "2026-12-04T00:00:00+00:00", "candidates": []})
    write_json_atomic(d / "review.json", {"options": {"layout": "crop", "hook": False, "subtitles": "none"}})
    return Project(pid, d)


def _render(c, project, start, end):
    from sharkyclips.web import state

    r = _new(c, project, start, end, texts="own")
    assert r.status_code == 200, r.text
    cid = r.json()["clip_id"]

    def ready():
        got = c.get(f"/api/easy/projects/{project.id}").json()
        me = next((x for x in got["clips"] if x["id"] == cid), None)
        if me and me["render"]["status"] == "error":
            raise AssertionError(me["render"])
        return _idle() and me is not None and me["render"]["status"] == "ready"

    _wait(ready, 300)
    clip = state.load_clips(project)[cid]
    return cid, project.dir / "clips" / clip["file"]


@needs_ff
def test_cuts_are_frame_accurate_and_the_poster_is_the_first_frame(tmp_path):
    import io

    from PIL import Image

    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    project = _coded_project("mc-frames", 16.0, audio=True)
    fps = 30
    results = []
    with _client() as c:
        # in the middle of a GOP (keyframes at 0 s and 8.33 s), the very start, the very end
        for start, end in ((4.37, 9.5), (0.0, 5.0), (11.0, 16.0)):
            cid, path = _render(c, project, start, end)
            first = _first_frame(path, tmp_path / f"{cid}.png")
            got = _frame_no(first)
            want = round(start * fps)
            results.append((cid, start, want, got))
            assert abs(got - want) <= 1, f"{cid}: wanted frame {want} ({start} s), the clip starts at frame {got}"
            info = shortsfmt.probe(path)
            assert info["height"] > info["width"]
            assert abs(float(info["duration"]) - (end - start)) < 0.25, (cid, info["duration"])
            # the card's picture is the rendered clip's own first frame (pixels compared)
            r = c.get(f"/api/projects/{project.id}/clips/{cid}/poster.jpg")
            assert r.status_code == 200
            poster = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float32)
            if poster.shape != first.shape:
                poster = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB").resize(first.shape[1::-1]), dtype=np.float32)
            assert float(np.abs(poster - first).mean()) < 6.0, cid
            assert _frame_no(poster) == got
    print("frame accuracy:", results)


@needs_ff
def test_a_video_without_sound_still_makes_a_clip(tmp_path):
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    project = _coded_project("mc-silent", 12.0, audio=False)
    with _client() as c:
        cid, path = _render(c, project, 2.0, 9.0)
        info = shortsfmt.probe(path)
        assert info["height"] > info["width"] and abs(float(info["duration"]) - 7.0) < 0.3
        assert abs(_frame_no(_first_frame(path, tmp_path / "s.png")) - 60) <= 1


# ===================================================================== the manual golden path on the API


def test_manual_clip_to_fake_youtube_and_upload_history(yt):  # noqa: F811
    """Manual clip -> own texts typed (Turkish) -> render -> Share (twice, a double click) -> on (fake)
    YouTube exactly once, with the typed title and tags -> in Upload history."""
    from sharkyclips import history
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    project = _project("mc-golden", 2)
    with _client() as c:
        cid = _new(c, project, 6.0, 13.0, texts="own").json()["clip_id"]
        title = "Kaçırılan an: ĞÜŞİÖÇ 🦈"
        c.put(f"/api/publish/{project.id}/{cid}", json={"drafts": {"youtube": {
            "title": title, "description": "Elle seçtim.", "hashtags": ["kanalım"], "tags": ["kaçan an", "delta force"]}}})
        _wait(_idle, 300)
        a = c.post(f"/api/share/{project.id}/publish", json={"clips": [cid], "platforms": ["youtube"], "undo_s": 0})
        b = c.post(f"/api/share/{project.id}/publish", json={"clips": [cid], "platforms": ["youtube"], "undo_s": 0})
        assert a.status_code == 200, a.text
        assert b.status_code in (200, 400)  # the second press: refused, or nothing left to send

        last = {}

        def out():
            _drive(5)  # the publish loop (not running in tests) prepares and uploads it
            board = c.get(f"/api/share/{project.id}").json()
            card = next(x for x in board["clips"] if x["id"] == cid)
            last.update(card=card["status"], batch=board.get("batch"))
            if card["status"]["kind"] == "failed":
                raise AssertionError(card["status"])
            return card["status"]["kind"] == "shared" and _idle()

        try:
            _wait(out, 300)
        except AssertionError as exc:
            raise AssertionError(f"{exc}; last: {json.dumps(last)[:1500]}") from exc
        assert len(yt.videos) == 1, "a double press uploaded twice"
        v = next(iter(yt.videos.values()))
        assert v["snippet"]["title"] == title
        assert "kaçan an" in v["snippet"].get("tags", []) and "Elle seçtim." in v["snippet"]["description"]
        # never twice: sharing it again sends nothing
        again = c.post(f"/api/share/{project.id}/publish", json={"clips": [cid], "platforms": ["youtube"], "undo_s": 0})
        assert again.status_code == 400
        assert len(yt.videos) == 1
        rows = history.search("", "youtube")["rows"]
        assert any(r.get("clip_id") == cid and r.get("project_id") == project.id for r in rows), rows[:3]
        card = next(x for x in c.get(f"/api/share/{project.id}").json()["clips"] if x["id"] == cid)
        assert card["manual"] and card["title"] == title


def test_a_deleted_manual_clip_never_hands_its_id_or_texts_to_the_next_one():
    """Found on a real project: after deleting m01 the next manual clip was m01 again and showed the
    deleted clip's typed title. Ids are never reused; the texts go to the trash and come back on Restore."""
    from sharkyclips import trash
    from sharkyclips.web import multipost as M

    project = _long("mc-reuse")
    with _client() as c:
        cid = _new(c, project, 10, 20, texts="own").json()["clip_id"]
        M.save_clip_store(project, cid, drafts={"youtube": {"title": "Silinen başlık"}})
        r = c.post(f"/api/projects/{project.id}/clips/delete", json={"clip_ids": [cid]})
        assert r.status_code == 200, r.text
        tid = r.json()["item"]["id"]
        assert r.json()["item"]["titles"] == ["Silinen başlık"]  # the trash names it by the title you typed
        assert cid not in M._store(project)  # its texts went along to the trash
        new = _new(c, project, 30, 40, texts="own").json()["clip_id"]
        assert new != cid, "a deleted clip's id was handed out again"
        assert M.clip_store(project, new)["drafts"]["youtube"]["title"] == ""
        trash.restore(tid)
        assert M.clip_store(project, cid)["drafts"]["youtube"]["title"] == "Silinen başlık"
        ids = [x["id"] for x in c.get(f"/api/share/{project.id}").json()["clips"] if x.get("manual")]
        assert sorted(ids) == sorted([cid, new])

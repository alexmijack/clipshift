"""1.2.98 speed: the first look at the clips, the early game scan, the early project page, the guards
that keep a first-look clip from being shared, and the same-video cache."""

from __future__ import annotations

import shutil
import threading
import time
import wave

import numpy as np
import pytest

from sharkyclips import config, game, prefetch
from sharkyclips.errors import ClipShiftError
from sharkyclips.highlights import scorer
from sharkyclips.highlights.signals import REGISTRY
from sharkyclips.highlights.signals.base import ReasonEvent, SignalResult
from sharkyclips.project import Project, read_json, write_json_atomic

SR = 16000


@pytest.fixture(autouse=True)
def _no_leftover_projects():
    before = set(config.workspace_dir().iterdir())
    yield
    for d in set(config.workspace_dir().iterdir()) - before:
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


def _project(pid: str, seconds: int = 240) -> Project:
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    rng = np.random.default_rng(3)
    audio = rng.normal(0, 0.01, SR * seconds).astype(np.float32)
    for at in (40, 120, 200):  # three loud, wordy moments
        audio[at * SR:(at + 4) * SR] += np.sin(2 * np.pi * 220 * np.arange(4 * SR) / SR).astype(np.float32) * 0.5
    with wave.open(str(d / "audio.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    words = []
    for at in (40, 120, 200):
        words += [{"start": at + i * 0.5, "end": at + i * 0.5 + 0.4, "word": f" {w}"}
                  for i, w in enumerate("oh my god what was that insane play".split())]
    write_json_atomic(d / "transcript.json", {"language": "en", "created_at": "x", "model": "test",
                                              "segments": [{"start": 0, "end": seconds, "text": "", "words": words}]})
    write_json_atomic(d / "meta.json", {"title": "ranked game", "duration": float(seconds), "mode": "gaming"})
    return Project(pid, d)


class _SlowGame:
    """Stands in for the game signal (the one that reads the whole video): one kill at 120 s."""
    name = "game"
    seen: list = []

    def run(self, ctx):
        hl = ctx.project.dir / "highlights.json"
        type(self).seen.append(read_json(hl) if hl.is_file() else None)
        s = np.zeros(ctx.n)
        s[118:126] = 1.0
        return SignalResult("game", s, [ReasonEvent(120.0, "lol_doublekill", "2", 1.0)], {})


def _strip(res: dict) -> dict:
    return {k: v for k, v in res.items() if k not in ("created_at", "elapsed_seconds")}


def test_first_look_shows_quick_clips_then_the_same_final_result(monkeypatch):
    from sharkyclips.highlights.pipeline import run_highlights

    monkeypatch.setitem(REGISTRY, "game", _SlowGame)
    _SlowGame.seen = []
    a = _project("fl-a")
    res_a = run_highlights(a, fetch_chat=False, first_look=True)
    first = _SlowGame.seen[0]
    assert first is not None and first["preliminary"] is True  # written before the slow signal ran
    assert first["candidates"] and all(c["id"].startswith("p") for c in first["candidates"])
    assert "game" not in first["signals"]  # the quick signals only
    final = read_json(a.dir / "highlights.json")
    assert "preliminary" not in final and all(c["id"].startswith("c") for c in final["candidates"])
    assert any(r["code"] == "lol_doublekill" for c in final["candidates"] for r in c["reasons"])

    _SlowGame.seen = []
    b = _project("fl-b")
    res_b = run_highlights(b, fetch_chat=False)  # the old way: no first look
    assert _SlowGame.seen == [None]
    sa, sb = _strip(res_a), _strip(res_b)
    sa.pop("project_id"), sb.pop("project_id")
    for x in (sa, sb):
        for k in ("signals",):
            for v in x[k].values():
                v.pop("seconds", None)
    assert sa == sb  # the final result is exactly what it was without the first look
    assert list(res_a["signals"]) == list(res_b["signals"])  # same order as the mode's weights


def test_no_first_look_over_a_real_result(monkeypatch):
    from sharkyclips.highlights.pipeline import run_highlights

    monkeypatch.setitem(REGISTRY, "game", _SlowGame)
    p = _project("fl-again")
    run_highlights(p, fetch_chat=False)
    _SlowGame.seen = []
    run_highlights(p, fetch_chat=False, first_look=True)  # a re-run keeps the old clips until the end
    assert _SlowGame.seen and "preliminary" not in _SlowGame.seen[0]


def test_first_look_keeps_clips_made_by_hand_meanwhile(monkeypatch):
    from sharkyclips.highlights.pipeline import run_highlights

    class HandMade(_SlowGame):
        def run(self, ctx):
            from sharkyclips.edit import manual

            monkeypatch.setattr(manual, "has_source", lambda project: True)
            HandMade.made = manual.add(ctx.project, 10.0, 25.0)["id"]  # "Manual clip" during the first look
            return super().run(ctx)

    monkeypatch.setitem(REGISTRY, "game", HandMade)
    p = _project("fl-manual")
    res = run_highlights(p, fetch_chat=False, first_look=True)
    assert any(c["id"] == HandMade.made for c in read_json(p.dir / "highlights.json")["candidates"])
    assert not any(c["id"].startswith("p") for c in res["candidates"])


def test_partial_curve_is_the_quick_signals_only(monkeypatch):
    from sharkyclips.highlights.context import AnalysisContext
    from sharkyclips.highlights.modes import get_mode

    monkeypatch.setitem(REGISTRY, "game", _SlowGame)
    p = _project("fl-curve")
    got = []
    hype = scorer.compute_hype(AnalysisContext(p, get_mode("gaming")), on_partial=got.append)
    assert len(got) == 1 and "game" not in got[0].results and "game" in hype.results
    assert not np.allclose(got[0].smoothed, hype.smoothed)


def test_first_look_clips_are_watched_not_shared(monkeypatch):
    from fastapi.testclient import TestClient

    from sharkyclips.web import state
    from sharkyclips.web.app import app

    p = _project("fl-guard")
    write_json_atomic(p.dir / "highlights.json", {"preliminary": True, "mode": "gaming", "duration": 240.0,
                                                  "candidates": [{"id": "p01", "rank": 1, "start": 38.0, "end": 60.0,
                                                                  "duration": 22.0, "reasons": [], "text": "",
                                                                  "hype_score": 80, "hype_raw": 0.8}]})
    with pytest.raises(ClipShiftError) as e:
        state.refuse_first_look(p)
    assert e.value.code == "first_look"
    c = TestClient(app)
    for path, body in ((f"/api/share/{p.id}/publish", {"clips": ["p01"], "platforms": ["youtube"]}),
                       (f"/api/deck/{p.id}/decide", {"clip": "p01", "what": "pick"}),
                       (f"/api/easy/clips/{p.id}/p01/edit", {"title": "x"})):
        r = c.post(path, json=body)
        assert r.status_code >= 400, (path, r.status_code, r.text)
    from sharkyclips.web import easy

    assert easy._ensure_renders(p, auto=True, only=None, explicit=False) == []  # never rendered
    view = easy.view(p)
    assert view["preliminary"] is True and view["clips"][0]["id"] == "p01"


def test_the_next_step_queued_while_the_page_is_made_is_not_no_clips_found(monkeypatch):
    """1.2.106: the transcript step settled (and queued "find the clips") right after the steps were read: the page
    said "no clips found" for a moment (the golden path caught it in CI)."""
    from sharkyclips.web import app as A, easy
    from sharkyclips.web.jobs import Job

    p = _project("fl-gap")
    queue = []
    real = easy._steps
    monkeypatch.setattr(A.jobs, "for_project", lambda pid: list(queue))
    queue.append(Job("j1", "transcribe", "gpu", p.id, {}, None, status="done"))  # done, its follow-up not queued yet

    def steps(*a):
        out = real(*a)
        queue.append(Job("j2", "highlights", "gpu", p.id, {}, None))
        return out

    monkeypatch.setattr(easy, "_steps", steps)
    assert easy.view(p)["state"] == "working"
    monkeypatch.setattr(easy, "_steps", real)
    queue[1].status = "done"  # nothing left to do and no clips: now it is true
    assert easy.view(p)["state"] == "empty"


# ------------------------------------------------------------------ early game scan (prefetch)


def test_scan_waits_for_the_running_one(monkeypatch):
    p = _project("fl-scan")
    calls = []

    def fake_scan(project, gid, key, progress, exclusive):
        calls.append(exclusive)
        progress(60.0, 240.0)
        time.sleep(0.4)
        res = {"key": key, "game": gid, "obs": [], "reads": []}
        write_json_atomic(game._cache_path(project), res)
        return res

    monkeypatch.setattr(game, "_scan", fake_scan)
    monkeypatch.setattr(game, "scan_key", lambda project, gid: f"k-{gid}")
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("early", game.scan(p, "lol", exclusive=False)))
    t.start()
    time.sleep(0.1)
    assert game.scan_running(p)
    seen = []
    res = game.scan(p, "lol", on_progress=lambda d, total: seen.append(d))  # the analysis: waits
    t.join(5)
    assert calls == [False] and res["key"] == "k-lol" and out["early"]["key"] == "k-lol"
    assert seen and seen[0] == 60.0 and not game.scan_running(p)


def test_guess_game(monkeypatch):
    p = _project("fl-guess")
    m = p.load_meta()
    m["title"] = "League of Legends ranked"
    write_json_atomic(p.meta_path, m)
    assert prefetch.guess_game(p) == "lol"
    m["title"] = "2025-12-10 21-53-20"  # an OBS file name says nothing
    write_json_atomic(p.meta_path, m)
    monkeypatch.setattr(prefetch, "recent_game", lambda exclude=None, last=8: "lol")
    assert prefetch.guess_game(p) == "lol"
    monkeypatch.setattr(prefetch, "recent_game", lambda exclude=None, last=8: None)
    assert prefetch.guess_game(p) is None
    m["game"] = "other"
    write_json_atomic(p.meta_path, m)
    assert prefetch.guess_game(p) is None


def test_recent_game_needs_a_clear_majority(monkeypatch):
    import sharkyclips.project as proj

    def fake(games):
        out = []
        for i, g in enumerate(games):
            meta = {"created_at": f"2026-12-{i + 1:02d}T10:00:00+00:00", "game_detect": {"game": g}}
            out.append(type("P", (), {"id": f"x{i}", "load_meta": lambda self, m=meta: m})())
        monkeypatch.setattr(proj, "list_projects", lambda: out)

    fake(["lol", "lol", "lol", "delta_force"])
    assert prefetch.recent_game() == "lol"  # 3 of 4
    fake(["lol", "lol", "lol", "delta_force", "delta_force", "cs2"])
    assert prefetch.recent_game() is None  # 3 of 6: no clear favourite
    fake(["lol", "lol"])
    assert prefetch.recent_game() is None  # too few


# ------------------------------------------------------------------ early project page + same-video cache


def _tiny_video(path):
    import subprocess

    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10", "-f", "lavfi",
                    "-i", "sine=frequency=300", "-t", "4", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(path)], check=True, timeout=120)
    return path


def test_import_announces_the_project_before_the_audio(tmp_path):
    from sharkyclips.ingest import ingest

    video = _tiny_video(tmp_path / "Ranked game.mp4")
    seen = []

    def early(p):
        seen.append({"id": p.id, "audio": p.audio_path.is_file(), "meta": p.load_meta()})

    project = ingest(str(video), mode="gaming", on_project=early)
    assert len(seen) == 1 and seen[0]["id"] == project.id
    assert seen[0]["audio"] is False  # before the (slow) audio extraction
    assert seen[0]["meta"]["importing"] is True and seen[0]["meta"]["duration"] > 3
    assert seen[0]["meta"]["title"] == "Ranked game"
    final = project.load_meta()
    assert "importing" not in final and project.audio_path.is_file()
    seen.clear()
    ingest(str(video), mode="gaming", on_project=early)  # a known project: its meta is never replaced early
    assert seen and "importing" not in seen[0]["meta"]


def test_the_same_video_twice_is_not_transcribed_again(tmp_path, monkeypatch):
    from sharkyclips.web import app as A

    video = _tiny_video(tmp_path / "same video.mp4")
    calls = []
    monkeypatch.setattr(A, "submit_transcribe", lambda pid, lang=None: calls.append(("transcribe", pid)))
    monkeypatch.setattr(A, "submit_highlights", lambda pid, **kw: calls.append(("highlights", pid)))
    monkeypatch.setattr("sharkyclips.fullvideo.request", lambda *a, **kw: None)

    def run_import():
        job = A.submit_import(str(video), "gaming", "auto", video.name, extra={"easy": True})
        for _ in range(600):
            if A.jobs.get(job.id).status in ("done", "error"):
                break
            time.sleep(0.05)
        j = A.jobs.get(job.id)
        assert j.status == "done", j.error
        for _ in range(200):  # the follow-up runs right after the job reports done
            if calls:
                break
            time.sleep(0.05)
        return j.project_id

    pid = run_import()
    assert calls == [("transcribe", pid)]
    p = A.get_project(pid)
    write_json_atomic(p.transcript_path, {"language": "en", "segments": [], "model": "test"})
    calls.clear()
    assert run_import() == pid  # the same file is the same project
    assert calls == [("highlights", pid)]  # its transcript is used again: no second Whisper run

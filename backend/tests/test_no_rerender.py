"""1.2.87: adding, trimming or deleting ONE clip touches only that clip.

The 1.2.86 bug: with "Check swears strictly" on, a clip made by hand ran the deep swear check over its
own range, and then every other clip of the project was made again (viktor penta: c01, c02, c08...).
Root cause, three parts:
  1. on_job_finished re-made every "outdated" clip after a swearscan / voices job (keep_existing=False)
  2. "outdated" was judged on the swear file as a whole (the mtime of swearscan.json), so the check of
     one clip made all clips old
  3. the check of one clip WROTE swearscan.json with that clip's results only: the others lost theirs
The share that got stuck in the first try (only 1. switched off): the other clips stayed "outdated",
so the share sheet sent them to a fresh export (GPU lane, behind the new clip's check / render)
instead of uploading the clip itself.

Here: hashes + mtimes of the other clips' files never change (new clip, trim, delete, strict setting
switched), a shared clip's file never changes, the next share right after a new clip uploads the clip
itself at once (fake YouTube), and the new clip's swear is bleeped (fake Whisper, real ffmpeg render).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess

import numpy as np
import pytest

from sharkyclips import config
from sharkyclips.project import Project, write_json_atomic
from test_publishing import _client, _idle, _wait, cfg, yt  # noqa: F401 - fixtures

FF = shutil.which("ffmpeg")
SR = 16000
SECONDS = 26.0
SWEAR = (21.0, 21.4)  # a loud 1500 Hz burst in the source: the fake Whisper hears "fuck" there


# ===================================================================== the fake deep check


def _burst(x: np.ndarray) -> list[tuple[float, float]]:
    """Where x carries the 1500 Hz marker tone (10 ms frames)."""
    hop = SR // 100
    n = len(x) // hop
    if n < 3:
        return []
    fr = x[: n * hop].reshape(n, hop)
    t = np.arange(hop) / SR
    c, s = np.cos(2 * np.pi * 1500 * t), np.sin(2 * np.pi * 1500 * t)
    mag = np.sqrt((fr @ c) ** 2 + (fr @ s) ** 2) / hop
    total = np.sqrt(np.mean(fr ** 2, axis=1)) + 1e-9
    on = (mag / total) > 0.45
    out, i = [], 0
    while i < n:
        if on[i]:
            j = i
            while j < n and on[j]:
                j += 1
            if j - i >= 8:
                out.append((i / 100, j / 100))
            i = j
        else:
            i += 1
    return out


def fake_asr(x, lang, prompt=None, temperature=0.0, hotwords=None):
    words = [{"start": a, "end": b, "word": " fuck", "probability": 0.9} for a, b in _burst(np.asarray(x, np.float32))]
    return [{"start": 0.0, "end": len(x) / SR, "text": " ".join(w["word"] for w in words), "avg_logprob": -0.3,
             "no_speech_prob": 0.1, "compression_ratio": 1.2, "words": words}]


@pytest.fixture
def strict(monkeypatch, cfg):  # noqa: F811
    """Easy, "Check swears strictly" on, no AI; the deep check runs with the fake Whisper."""
    from sharkyclips.voices import swearscan
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    config.update(auto_analyze=False, easy_swear_strict=True)
    monkeypatch.setattr(A, "llm_available", lambda: False)
    monkeypatch.setattr(swearscan, "_default_engines", lambda need_sep=True: swearscan.ScanEngines(
        asr=fake_asr, aligner=None, judge=lambda batch, lang: {}))
    yield
    _wait(_idle, 300)
    config.update(auto_analyze=None, easy_swear_strict=None)
    for d in config.workspace_dir().glob("nore-*"):
        shutil.rmtree(d, ignore_errors=True)


def _project(pid: str) -> Project:
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    a, b = SWEAR
    expr = f"0.05*sin(2*PI*300*t)+0.7*between(t\\,{a}\\,{b})*sin(2*PI*1500*t)"
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size=320x180:rate=30:duration={SECONDS}", "-f", "lavfi", "-i",
                    f"aevalsrc={expr}:s=48000:d={SECONDS}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "source.mp4")],
                   check=True, capture_output=True)
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(d / "source.mp4"), "-ac", "1", "-ar",
                    "16000", str(d / "audio.wav")], check=True, capture_output=True)
    write_json_atomic(d / "meta.json", {"title": f"Stream {pid}", "duration": SECONDS, "width": 320, "height": 180,
                                        "fps": 30, "audio_codec": "aac", "mode": "gaming"})
    words = [{"start": 0.5 + i, "end": 1.1 + i, "word": f" word{i}"} for i in range(20)]
    words.append({"start": a, "end": b, "word": " fuck", "probability": 0.95})
    words += [{"start": 22.0 + i, "end": 22.6 + i, "word": f" more{i}"} for i in range(3)]
    write_json_atomic(d / "transcript.json", {"language": "en", "created_at": "t1",
                                              "segments": [{"start": 0.5, "end": 25.0, "words": words}]})
    cands = []
    for i in range(3):  # c01 1-6, c02 8-13, c03 15-20 s
        s = 1.0 + i * 7.0
        cands.append({"id": f"c{i + 1:02d}", "rank": i + 1, "start": s, "end": s + 5.0, "duration": 5.0, "peak": s + 2.5,
                      "score": 0.9 - i * 0.1, "text": f"clip number {i + 1}",
                      "reasons": [{"code": "loudness_spike", "t": s + 2.5, "strength": 1}],
                      "publish": {"available": True, "viral_score": 80 - i, "viral_label": "high",
                                  "titles": [f"Huge play {i + 1}", f"Alt title {i + 1}"],
                                  "hashtags": ["#deltaforce", "#gaming"],
                                  "description": f"What a moment {i + 1}.\n\n#deltaforce #gaming",
                                  "language": "en"}})
    write_json_atomic(d / "highlights.json", {"created_at": "2026-12-01T00:00:00+00:00", "candidates": cands})
    write_json_atomic(d / "review.json", {"highlights_created_at": "2026-12-01T00:00:00+00:00",
                                          "accepted": [c["id"] for c in cands]})
    project = Project(pid, d)
    from sharkyclips import easy as E

    E.save(project, easy=True, created_at="2026-12-01T00:00:00+00:00", notified_for="2026-12-01T00:00:00+00:00")
    return project


def _clips(project: Project) -> dict:
    from sharkyclips.web import state

    return state.load_clips(project)


def _snap(project: Project, cids) -> dict:
    """Per clip: the file's SHA-256 + mtime, its clips.json entry without bookkeeping, its titles / drafts."""
    from sharkyclips.web import multipost as M, state

    out = {}
    hl = state.load_highlights(project) or {}
    for cid in cids:
        clip = _clips(project)[cid]
        p = project.dir / "clips" / clip["file"]
        out[cid] = {"sha": hashlib.sha256(p.read_bytes()).hexdigest(), "mtime": p.stat().st_mtime_ns,
                    "entry": {k: v for k, v in clip.items() if k != "bleep_fp2"},
                    "titles": (next(c for c in hl["candidates"] if c["id"] == cid).get("publish") or {}).get("titles"),
                    "drafts": (M._store(project).get(cid) or {}).get("drafts")}
    return out


def _ready(project: Project, cid: str):
    def ok():
        return _idle() and cid in _clips(project)
    return ok


def _first_renders(project: Project) -> dict:
    """What Easy does after the clips are found: the deep check over the clips, then their renders."""
    from sharkyclips.web import easy as WE
    from sharkyclips.web.voices_api import submit_swearscan

    submit_swearscan(project.id, clip_ids=["c01", "c02", "c03"])
    _wait(_idle, 300)
    WE.ensure_renders(project, auto=False, explicit=True)
    _wait(lambda: _idle() and len(_clips(project)) == 3, 600)
    scan = json.loads((project.dir / "swearscan.json").read_text())
    assert scan["ranges"] and all(c["bleep_fp2"] for c in _clips(project).values())
    return scan


def _scan_jobs(project: Project) -> list:
    from sharkyclips.web import app as A

    return [j for j in A.jobs.for_project(project.id) if j.kind == "swearscan"]


# ===================================================================== the swear file adds, never replaces


def test_the_check_of_one_clip_adds_to_the_swear_file(tmp_path):
    from sharkyclips.voices import swearscan

    assert swearscan.subtract([(10, 20)], [(12, 14), (18, 30)]) == [(10.0, 12.0), (14.0, 18.0)]
    assert swearscan.subtract([(10, 20)], [(9, 21)]) == []
    assert swearscan.subtract([(10, 20)], [(10.3, 20)]) == []  # a sliver under 0.75 s is not listened to
    assert swearscan.union([(5, 8), (1, 3), (2, 4)]) == [(1, 4), (5, 8)]


@pytest.mark.requires_ffmpeg
def test_merge_keeps_every_old_result_and_listens_only_to_the_new_part(strict):
    from sharkyclips.voices import swearscan

    project = _project("nore-merge")
    eng = swearscan.ScanEngines(asr=fake_asr, aligner=None, judge=lambda b, lang: {})
    first = swearscan.run_scan(project, engines=eng, ranges=[(0.0, 14.5)], judge=False)
    old_items = json.dumps(first["items"], sort_keys=True)
    stamp = (project.dir / "swearscan.json").stat().st_mtime_ns
    # a range checked before: nothing is listened to, the file stays as it is
    same = swearscan.run_scan(project, engines=eng, ranges=[(1.0, 13.0)], judge=False, merge=True)
    assert (project.dir / "swearscan.json").stat().st_mtime_ns == stamp and same["ranges"] == first["ranges"]
    # a new clip at 18.5-25 s (overlapping the old range's end is fine): added, the old results stay
    calls = []
    eng2 = swearscan.ScanEngines(asr=lambda x, *a, **k: calls.append(len(x)) or fake_asr(x, *a, **k), aligner=None)
    data = swearscan.run_scan(project, engines=eng2, ranges=[(12.0, 25.0)], judge=False, merge=True)
    assert data["ranges"] == [[0.0, 25.0]]
    olds = [it for it in data["items"] if (it["start"] + it["end"]) / 2 <= 14.5]
    assert json.dumps(olds, sort_keys=True) == old_items
    sw = [it for it in data["items"] if it["word"] == "fuck"]
    assert sw and abs(sw[0]["start"] - SWEAR[0]) < 0.3, data["items"]  # the new clip's swear is found
    assert calls and max(calls) <= SR * 14  # only the new part (14.5-25 s) was listened to
    assert swearscan.load(project)["ranges"] == [[0.0, 25.0]]


# ===================================================================== the fingerprint is per clip


@pytest.mark.requires_ffmpeg
def test_the_fingerprint_follows_only_the_clips_own_inputs(strict):
    from sharkyclips.edit import bleepcheck
    from sharkyclips.voices import swearscan

    project = _project("nore-fp")
    c01 = {"id": "c01", "start": 1.0, "end": 6.0}
    write_json_atomic(project.dir / "swearscan.json", {
        "version": swearscan.VERSION, "rules": swearscan.RULES, "ranges": [[0, 7]], "transcript_created_at": "t1",
        "items": [{"start": 3.0, "end": 3.3, "word": "damn", "status": "sure", "score": 1.0, "bleep": [3.0, 3.3]}]})
    fp = bleepcheck.clip_fingerprint(project, c01)
    # another clip's check (range + item far away), the strictness setting, a learned-word stamp: same
    data = json.loads((project.dir / "swearscan.json").read_text())
    data["ranges"].append([18, 25])
    data["items"].append({"start": 21.0, "end": 21.4, "word": "fuck", "status": "sure", "score": 1.0, "bleep": [21, 21.4]})
    write_json_atomic(project.dir / "swearscan.json", data)
    config.update(easy_swear_strict=False)
    assert bleepcheck.clip_fingerprint(project, c01) == fp
    # a swear found inside the clip, a bleep fix for it, an edit of its bleeps: changed
    data["items"].append({"start": 4.0, "end": 4.2, "word": "shit", "status": "sure", "score": 1.0, "bleep": [4, 4.2]})
    write_json_atomic(project.dir / "swearscan.json", data)
    fp2 = bleepcheck.clip_fingerprint(project, c01)
    assert fp2 != fp
    write_json_atomic(project.dir / "bleep_fixes.json", {"c02": [[9, 10]]})
    assert bleepcheck.clip_fingerprint(project, c01) == fp2
    write_json_atomic(project.dir / "bleep_fixes.json", {"c01": [[3, 4]]})
    assert bleepcheck.clip_fingerprint(project, c01) != fp2
    assert bleepcheck.clip_fingerprint(project, {**c01, "edit": {"unbleep": [[3.0, 3.3]]}}) != \
        bleepcheck.clip_fingerprint(project, c01)


@pytest.mark.requires_ffmpeg
def test_a_clip_rendered_before_the_update_gets_its_own_fingerprint_when_still_current(strict):
    from sharkyclips.clips import ClipOptions
    from sharkyclips.edit import bleepcheck
    from sharkyclips.web import state

    project = _project("nore-old")
    opts = ClipOptions().to_dict()
    cand = {"id": "c01", "start": 1.0, "end": 6.0}
    (project.dir / "clips").mkdir()
    (project.dir / "clips" / "01_c01.mp4").write_bytes(b"x" * 100)
    state.save_clip(project, "c01", {"file": "01_c01.mp4", "id": "c01", "start": 1.0, "end": 6.0, "options": opts,
                                     "bleep_fp": bleepcheck.inputs_fingerprint(project, cand, opts)})
    assert bleepcheck.bleeps_current(project, _clips(project)["c01"], cand, opts)
    assert _clips(project)["c01"]["bleep_fp2"] == bleepcheck.clip_fingerprint(project, cand)
    # now a check of another range changes swearscan.json: the clip stays current (old rule: outdated)
    write_json_atomic(project.dir / "swearscan.json", {"version": 1, "ranges": [[18, 25]], "items": []})
    assert bleepcheck.inputs_fingerprint(project, cand, opts) != _clips(project)["c01"]["bleep_fp"]
    assert bleepcheck.bleeps_current(project, _clips(project)["c01"], cand, opts)
    assert (project.dir / "clips" / "01_c01.mp4").read_bytes() == b"x" * 100


# ===================================================================== the real flow (ffmpeg renders)


@pytest.mark.requires_ffmpeg
def test_new_trimmed_and_deleted_clips_never_touch_the_other_clips(strict):
    from sharkyclips.web import state

    project = _project("nore-flow")
    first = _first_renders(project)
    before = _snap(project, ["c01", "c02", "c03"])
    with _client() as c:
        # 1. a clip made by hand (overlaps c03's end), strict check on
        r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 18.5, "end": 25.0, "texts": "own"})
        assert r.status_code == 200, r.text
        cid = r.json()["clip_id"]
        _wait(_ready(project, cid), 600)
        scans = _scan_jobs(project)
        assert scans[-1].params["clip_ids"] == [cid] and scans[-1].status == "done"
        assert _snap(project, ["c01", "c02", "c03"]) == before
        scan = json.loads((project.dir / "swearscan.json").read_text())
        for it in first["items"]:  # the other clips' deep check results are all still there
            assert it in scan["items"]
        assert scan["ranges"][0][0] <= first["ranges"][0][0] and scan["ranges"][-1][1] >= 24.9
        # its swear is bleeped (checked in the finished file by the bleep guarantee)
        rep = _clips(project)[cid]["edits"]["bleep_report"]
        assert rep["ok"] and rep["expected"] >= 1 and rep["audible"] == 0, rep
        assert any(w["word"].lower().startswith("fuck") for w in rep["items"]), rep
        assert rep["strictness"] in ("strict", "paranoid")
        # every clip is "ready", none "outdated" (no fresh export when shared)
        v = c.get(f"/api/easy/projects/{project.id}").json()
        assert all(x["render"]["status"] == "ready" and not x["render"]["outdated"] for x in v["clips"]), \
            [(x["id"], x["render"]) for x in v["clips"]]

        # 2. the clip made by hand is made longer / shorter: only it is made again
        mine = _snap(project, [cid])[cid]
        nscan = len(_scan_jobs(project))
        r = c.post(f"/api/easy/clips/{project.id}/{cid}/edit", json={"start": 17.0, "end": 24.0})
        assert r.status_code == 200, r.text
        _wait(lambda: _idle() and _clips(project)[cid]["start"] == 17.0, 600)
        assert _snap(project, [cid])[cid]["sha"] != mine["sha"]
        assert _snap(project, ["c01", "c02", "c03"]) == before
        # 17-18.5 s was checked before (with c03 and the clip's own padding): nothing is listened to again
        assert len(_scan_jobs(project)) == nscan
        # 3. a found clip trimmed: only that one
        r = c.post(f"/api/easy/clips/{project.id}/c02/edit", json={"start": 7.5, "end": 13.0})
        assert r.status_code == 200, r.text
        _wait(lambda: _idle() and abs(_clips(project)["c02"]["start"] - 7.5) < 0.05, 600)
        after = _snap(project, ["c01", "c03", cid])
        assert after["c01"] == before["c01"] and after["c03"] == before["c03"]
        assert after[cid]["sha"] == _snap(project, [cid])[cid]["sha"]
        keep = _snap(project, ["c02", "c03", cid])
        # 4. a clip deleted: the others stay as they are
        r = c.post(f"/api/projects/{project.id}/clips/delete", json={"clip_ids": ["c01"]})
        assert r.status_code == 200, r.text
        _wait(_idle, 300)
        c.get(f"/api/easy/projects/{project.id}")  # the board is opened again
        _wait(_idle, 300)
        assert "c01" not in _clips(project)
        assert _snap(project, ["c02", "c03", cid]) == keep
        # 5. "Check swears strictly" switched off, then another clip made by hand: the others stay
        assert c.put("/api/easy/settings", json={"swear_strict": "normal"}).status_code == 200
        _wait(_idle, 60)
        assert _snap(project, ["c02", "c03", cid]) == keep
        r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 2.0, "end": 7.5, "texts": "own"})
        cid2 = r.json()["clip_id"]
        _wait(_ready(project, cid2), 600)
        assert _snap(project, ["c02", "c03", cid]) == keep
        assert _clips(project)[cid2]["options"]["swear_strict"] == "normal"  # the new setting: new clips
        # ... and switched on again: still nothing re-made by itself
        c.put("/api/easy/settings", json={"swear_strict": "auto"})
        c.post(f"/api/easy/projects/{project.id}/prepare")
        c.post(f"/api/easy/projects/{project.id}/more")
        _wait(_idle, 300)
        assert _snap(project, ["c02", "c03", cid]) == keep
    assert state.load_clips(project)


@pytest.mark.requires_ffmpeg
def test_a_share_right_after_a_new_clip_uploads_at_once_and_a_shared_file_never_changes(strict, yt):  # noqa: F811
    from sharkyclips.web import easy as WE, multipost as MP

    project = _project("nore-share")
    _first_renders(project)
    before = _snap(project, ["c01", "c02", "c03"])
    with _client() as c:
        r = c.post(f"/api/easy/projects/{project.id}/clips", json={"start": 18.5, "end": 25.0, "texts": "own"})
        cid = r.json()["clip_id"]
        # right away, while the new clip's check / render wait or run: c02 goes to (fake) YouTube
        r = c.post(f"/api/publish/{project.id}/c02", json={"platforms": ["youtube"], "when": "now"})
        assert r.status_code == 200, r.text
        res = r.json()["results"]["youtube"]
        assert res["status"] == "uploading", res  # the clip itself, never "preparing" a fresh export
        _wait(lambda: MP.clip_states(project, "c02")["youtube"]["status"] == "published", 120)
        assert len(yt.videos) == 1
        _wait(_ready(project, cid), 600)
        assert _snap(project, ["c01", "c02", "c03"]) == before
        # c01 shared as well after the new clip is there: still the clip itself, at once
        r = c.post(f"/api/publish/{project.id}/c01", json={"platforms": ["youtube"], "when": "now"}).json()
        assert r["results"]["youtube"]["status"] == "uploading", r
        _wait(lambda: MP.clip_states(project, "c01")["youtube"]["status"] == "published", 120)
        assert len(yt.videos) == 2
        # the shared clip's inputs change (a swear found inside c02 by a later check): its file still never
        # changes by itself - not after a job, not after "Try again", not after smart cuts
        data = json.loads((project.dir / "swearscan.json").read_text())
        data["items"].append({"start": 10.0, "end": 10.3, "word": "shit", "status": "sure", "score": 1.0,
                              "bleep": [10.0, 10.3], "spk": None})
        write_json_atomic(project.dir / "swearscan.json", data)
        from types import SimpleNamespace

        for kind in ("swearscan", "voices", "render", "analyze"):
            WE.on_job_finished(SimpleNamespace(project_id=project.id, kind=kind, status="done", params={}))
        c.post(f"/api/easy/projects/{project.id}/retry")
        c.post(f"/api/easy/projects/{project.id}/prepare")
        _wait(_idle, 300)
        now = _snap(project, ["c01", "c02"])
        assert now["c02"]["sha"] == before["c02"]["sha"] and now["c02"]["mtime"] == before["c02"]["mtime"]
        assert now["c01"]["sha"] == before["c01"]["sha"]
        assert WE.is_shared(project, "c02") and not WE.is_shared(project, "c03")


@pytest.mark.requires_ffmpeg
def test_a_second_clip_joins_the_waiting_check_instead_of_being_dropped(strict):
    """1.2.85: the job key let one swear check per project in: a second clip made by hand while the
    first one's check waited was never checked (its render used the transcript only)."""
    from sharkyclips.voices import swearscan
    from sharkyclips.web import app as A
    from sharkyclips.web.voices_api import submit_swearscan

    project = _project("nore-join")
    A.jobs.set_paused(True)
    try:
        a = submit_swearscan(project.id, clip_ids=["c01"])
        b = submit_swearscan(project.id, clip_ids=["c03"])
        assert a is b and a.status == "queued" and a.params["clip_ids"] == ["c01", "c03"]
    finally:
        A.jobs.set_paused(False)
    _wait(_idle, 300)
    rs = swearscan.load(project)["ranges"]
    assert any(x <= 1.0 and y >= 6.0 for x, y in rs) and any(x <= 15.0 and y >= 20.0 for x, y in rs), rs

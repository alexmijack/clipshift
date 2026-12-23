"""1.2.99: the best clip first. Its AI analysis runs alone, then the voice pass and its deep swear check, then its
video, while the other clips are still being analysed (1.2.98 rendered nothing before every clip was analysed).
The share-safety chain is the same for it: no video before its analysis, the voice pass and its swear check."""

from types import SimpleNamespace

import pytest

from sharkyclips import config, easy as E
from sharkyclips.project import write_json_atomic
from test_publishing import _project, cfg  # noqa: F401 - fixture


def _job(kind, status="running", **params):
    return SimpleNamespace(kind=kind, status=status, params=params, project_id=None, key=None)


@pytest.fixture
def first(monkeypatch, cfg):  # noqa: F811
    from sharkyclips.web import easy as WE
    from sharkyclips.web import voices_api

    project = _project("first-clip", 3)
    hl_path = project.dir / "highlights.json"
    import json

    hl = json.loads(hl_path.read_text(encoding="utf-8"))
    for c in hl["candidates"][1:]:  # only the best clip is analysed so far
        c["publish"] = {"available": False}
    write_json_atomic(hl_path, hl)
    E.save(project, easy=True)
    jobs = {"list": [_job("analyze", ranks=None)]}
    monkeypatch.setattr(WE._app().jobs, "for_project", lambda pid: list(jobs["list"]))
    asked = []
    monkeypatch.setattr(WE, "ensure_renders", lambda p, **k: asked.append(k) or [k.get("only")])
    checked = {"c01": True}
    monkeypatch.setattr(voices_api, "unchecked", lambda p, cid: not checked.get(cid))
    config.update(easy_swear_strict="auto")
    return SimpleNamespace(WE=WE, project=project, jobs=jobs, asked=asked, checked=checked, hl_path=hl_path)


def test_best_clip_renders_while_the_others_are_analysed(first):
    got = first.WE.render_first(first.project, E.load(first.project))
    assert got == "c01"
    assert first.asked == [{"only": "c01", "keep_existing": True, "front": True}]  # ahead of the long analysis


@pytest.mark.parametrize("kind", ["voices", "highlights", "transcribe", "shape", "proofread"])
def test_waits_for_the_safety_chain(first, kind):
    first.jobs["list"].append(_job(kind, status="queued"))
    assert first.WE.render_first(first.project, E.load(first.project)) is None
    assert first.asked == []


def test_only_waits_for_checks_that_cover_the_best_clip(first):
    from sharkyclips.edit import proof

    first.jobs["list"].append(_job("swearscan", status="queued", clip_ids=["c01"]))
    assert first.WE.render_first(first.project, E.load(first.project)) is None  # its own swear check
    first.jobs["list"][-1] = _job("swearscan", status="queued", clip_ids=["c02", "c03"])
    first.jobs["list"].append(_job("proofread", status="queued", clip_ids=[]))  # every clip ...
    assert first.WE.render_first(first.project, E.load(first.project)) is None  # ... c01's captions not yet
    p = proof.cache_path(first.project, "c01")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{}", encoding="utf-8")  # proofread alone already: the full pass skips it
    assert first.WE.render_first(first.project, E.load(first.project)) == "c01"


def test_best_clip_swear_check_first_then_the_others(first, monkeypatch):
    from sharkyclips.web import voices_api

    sent = []
    monkeypatch.setattr(voices_api, "submit_swearscan", lambda pid, clip_ids=None, front=False, **k:
                        sent.append((clip_ids, front)))
    monkeypatch.setattr(first.WE, "_voices_ok", lambda: True)
    monkeypatch.setattr(first.WE, "pipeline_busy", lambda pid: True)
    pid = first.project.id
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="voices", status="done", params={}))
    assert sent == [(["c01"], True)]  # the best clip alone, ahead of the analysis
    first.checked.update(c02=False, c03=False)
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="swearscan", status="done",
                                             params={"clip_ids": ["c01"]}))
    assert sent[-1] == (["c02", "c03"], False)  # then the other top clips, in the normal order
    n = len(sent)
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="swearscan", status="done",
                                             params={"clip_ids": ["c02", "c03"]}))
    assert len(sent) == n  # never the same clips again (a clip at the video's end stays "unchecked")


def test_waits_for_its_own_swear_check(first):
    first.checked.clear()
    assert first.WE.render_first(first.project, E.load(first.project)) is None
    config.update(easy_swear_strict=False)  # the strict check is off: the normal bleeps are enough
    assert first.WE.render_first(first.project, E.load(first.project)) == "c01"


def test_never_before_any_clip_is_analysed_or_on_a_first_look(first):
    import json

    hl = json.loads(first.hl_path.read_text(encoding="utf-8"))
    hl["candidates"][0]["publish"] = {"available": False}
    write_json_atomic(first.hl_path, hl)
    assert first.WE.render_first(first.project, E.load(first.project)) is None
    hl["candidates"][0]["publish"] = {"available": True, "viral_score": 90}
    hl["preliminary"] = True
    write_json_atomic(first.hl_path, hl)
    assert first.WE.render_first(first.project, E.load(first.project)) is None
    assert first.asked == []


def test_a_finished_safety_job_starts_it(first, monkeypatch):
    monkeypatch.setattr(first.WE, "pipeline_busy", lambda pid: True)
    first.WE.on_job_finished(SimpleNamespace(project_id=first.project.id, kind="swearscan", status="done", params={}))
    assert first.asked and first.asked[0]["only"] == "c01"


def test_first_analysis_does_the_best_clip_then_the_rest(monkeypatch, cfg):  # noqa: F811
    from sharkyclips.web import app as A

    project = _project("first-analyze", 3)
    seen = []

    def fake_submit(kind, lane, pid, params, run, then=None, **kw):
        seen.append(dict(params))
        return SimpleNamespace(params=params, then=then, to_dict=lambda: {})

    monkeypatch.setattr(A.jobs, "submit", fake_submit)
    job = A.submit_analyze(project.id, first=True)
    assert seen[0]["ranks"] == [1] and seen[0]["first"] is True
    job.then(job)  # the best clip is done: the others follow (the best one's cached work is reused)
    assert seen[1]["ranks"] is None and seen[1]["first"] is False
    one = _project("first-analyze-one", 1)
    A.submit_analyze(one.id, first=True)
    assert seen[2]["ranks"] is None and seen[2]["first"] is False  # a single clip: one job


def test_swear_check_goes_ahead_of_the_rest_of_the_analysis(monkeypatch, cfg):  # noqa: F811
    from sharkyclips.web import app as A
    from sharkyclips.web import voices_api

    calls = []
    monkeypatch.setattr(A.jobs, "submit", lambda *a, **k: calls.append(k) or SimpleNamespace(to_dict=lambda: {}))
    voices_api.submit_swearscan("x-project", clip_ids=["c01"], front=True)
    assert calls[-1]["front"] is True


def test_best_clip_proofread_does_not_swallow_the_full_one(monkeypatch, cfg):  # noqa: F811
    from sharkyclips.web import app as A
    from sharkyclips.web import voices_api

    calls = []
    monkeypatch.setattr(A.jobs, "submit", lambda *a, **k: calls.append(k) or SimpleNamespace(to_dict=lambda: {}))
    voices_api.submit_proofread("x-project", clip_ids=["c01"], front=True)
    voices_api.submit_proofread("x-project")
    assert calls[0]["key"] == "proofread:x-project:c01"  # own key: dedupe must not drop the job for every clip
    assert calls[1]["key"] is None


def test_best_clip_is_shaped_before_its_swear_check(first, monkeypatch):
    shaped = []
    monkeypatch.setattr(first.WE, "submit_shape", lambda pid, ids: shaped.append(ids))
    monkeypatch.setattr(first.WE.shaping, "needs_shape", lambda *a: True)
    E.save(first.project, v2=True)  # Easy 2.0 shapes clips
    pid = first.project.id
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="analyze", status="done", params={"first": True}))
    assert shaped == [["c01"]]  # shaping may move its range: before the check, not after
    shaped.clear()
    monkeypatch.setattr(first.WE.shaping, "needs_shape", lambda *a: False)
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="analyze", status="done", params={"first": True}))
    assert shaped == []


def test_best_clip_voices_first_then_the_others_then_their_checks(first, monkeypatch):
    """1.2.100: the voice pass of the best clip alone (113 s for every clip held its swear check back); the other
    clips' pass follows it and their swear checks wait for their voices, as before."""
    from sharkyclips.web import voices_api

    voices, scans = [], []
    monkeypatch.setattr(voices_api, "submit_voices", lambda pid, whole=False, clip_ids=None, first=False:
                        voices.append((clip_ids, first)))
    monkeypatch.setattr(voices_api, "submit_swearscan", lambda pid, clip_ids=None, front=False, **k:
                        scans.append((clip_ids, front)))
    monkeypatch.setattr(first.WE, "_voices_ok", lambda: True)
    monkeypatch.setattr(first.WE, "pipeline_busy", lambda pid: True)
    pid = first.project.id
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="highlights", status="done", params={}))
    assert voices == [(["c01"], True)]
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="voices", status="done",
                                             params={"clip_ids": ["c01"], "first": True}))
    assert voices[-1] == (["c02", "c03"], False) and scans == [(["c01"], True)]
    first.checked.update(c02=False, c03=False)
    first.jobs["list"].append(_job("voices", status="queued", clip_ids=["c02", "c03"]))
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="swearscan", status="done",
                                             params={"clip_ids": ["c01"]}))
    assert scans == [(["c01"], True)]  # the others' checks wait for their voices
    first.jobs["list"].pop()
    first.WE.on_job_finished(SimpleNamespace(project_id=pid, kind="voices", status="done",
                                             params={"clip_ids": ["c02", "c03"], "first": False}))
    assert scans[-1] == (["c02", "c03"], False)


def test_the_other_clips_voice_pass_does_not_hold_the_best_clip_back(first):
    first.jobs["list"].append(_job("voices", status="queued", clip_ids=["c02", "c03"]))
    assert first.WE.render_first(first.project, E.load(first.project)) == "c01"
    first.asked.clear()
    first.jobs["list"][-1] = _job("voices", status="running", clip_ids=["c01"])
    assert first.WE.render_first(first.project, E.load(first.project)) is None and first.asked == []

"""1.2.79 (phase D10) the calm share sheet: "You can undo for 10 seconds" (a batch waits first, Undo
stops it before anything is sent, Share now skips the wait) and one picked time for the whole share
(1.2.116: the When picker sits in plain sight, not behind "More options")."""

from __future__ import annotations

import time
from datetime import timedelta

from sharkyclips import platforms as PF, publishing as P
from test_multipost import _client, _rendered
from test_publishing import _idle, _project, _wait, cfg  # noqa: F401 - fixtures
from test_share import share  # noqa: F401 - fixture


def _states(project, cids, platform="tiktok"):
    return {cid: ((PF.records(project).get(cid) or {}).get(platform) or {}).get("status") for cid in cids}


def test_undo_in_the_window_sends_nothing(share):  # noqa: F811
    from sharkyclips.web import share as S

    project = _project("pub-sheet-undo", 2)
    for cid in ("c01", "c02"):
        _rendered(project, cid)
    c = _client()
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01", "c02"], "platforms": ["tiktok"], "undo_s": 10})
    assert r.status_code == 200, r.text
    b = r.json()["batch"]
    assert b["state"] == "waiting" and b["go_at"] > time.time() + 5
    assert c.get(f"/api/share/{project.id}").json()["batch"]["state"] == "waiting"
    # a second share of the same video waits for this one
    again = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"]})
    assert again.status_code == 400
    u = c.post(f"/api/share/{project.id}/batch/undo", json={"batch_id": b["id"]})
    assert u.status_code == 200 and u.json()["batch"]["state"] == "undone"
    S.wait_batch(project.id, 5)
    assert _states(project, ["c01", "c02"]) == {"c01": None, "c02": None}  # nothing was started
    board = c.get(f"/api/share/{project.id}").json()
    assert {x["id"]: x["status"]["kind"] for x in board["clips"]}["c01"] == "not_shared"
    # undone twice is fine; the next share works at once
    assert c.post(f"/api/share/{project.id}/batch/undo", json={"batch_id": b["id"]}).status_code == 200
    assert c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"]}).status_code == 200
    S.wait_batch(project.id)


def test_the_next_clip_is_not_refused_in_the_undo_seconds_of_the_one_before(share):  # noqa: F811
    """1.2.108, several shares in a row: the clip before goes out now, the new one gets its own Undo seconds."""
    from sharkyclips.web import share as S

    project = _project("pub-sheet-row", 2)
    for cid in ("c01", "c02"):
        _rendered(project, cid)
    c = _client()
    c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"], "undo_s": 25})
    t0 = time.time()
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c02"], "platforms": ["tiktok"], "undo_s": 25})
    assert r.status_code == 200 and time.time() - t0 < 10, r.text
    assert r.json()["batch"]["state"] == "waiting" and [x["clip_id"] for x in r.json()["batch"]["rows"]] == ["c02"]
    _wait(_idle, 60)
    assert _states(project, ["c01", "c02"]) == {"c01": "ready", "c02": None}
    c.post(f"/api/share/{project.id}/batch/undo", json={})
    S.wait_batch(project.id, 5)
    assert _states(project, ["c02"]) == {"c02": None}


def test_share_now_skips_the_wait_and_undo_is_then_too_late(share):  # noqa: F811
    from sharkyclips.web import share as S

    project = _project("pub-sheet-go", 1)
    _rendered(project, "c01")
    c = _client()
    b = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"], "undo_s": 25}).json()["batch"]
    t0 = time.time()
    assert c.post(f"/api/share/{project.id}/batch/go", json={"batch_id": b["id"]}).status_code == 200
    S.wait_batch(project.id, 30)
    assert time.time() - t0 < 20  # it did not wait the 25 seconds
    _wait(_idle, 60)
    assert _states(project, ["c01"]) == {"c01": "ready"}  # by hand: file + texts ready
    late = c.post(f"/api/share/{project.id}/batch/undo", json={"batch_id": b["id"]})
    assert late.status_code == 400 and "Too late" in late.json()["error"]


def test_the_undo_window_is_capped_and_a_bad_value_means_none(share):  # noqa: F811
    from sharkyclips.web import share as S

    project = _project("pub-sheet-cap", 1)
    _rendered(project, "c01")
    c = _client()
    b = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"], "undo_s": 9999}).json()["batch"]
    assert b["go_at"] - b["started_at"] <= S.UNDO_MAX_S + 1
    c.post(f"/api/share/{project.id}/batch/undo", json={})
    S.wait_batch(project.id, 5)
    b = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"], "undo_s": "soon"}).json()["batch"]
    assert b["state"] == "running" and b["go_at"] is None
    S.wait_batch(project.id)


def test_a_waiting_batch_left_by_a_restart_shows_as_stopped(share):  # noqa: F811
    from sharkyclips.web import share as S

    project = _project("pub-sheet-stop", 1)
    S._save_batch(project, {"id": "old", "state": "waiting", "go_at": time.time() + 5, "started_at": time.time(),
                            "finished_at": None, "rows": [], "skipped": []})
    S._running.pop(project.id, None)
    assert S.batch_view(project)["state"] == "stopped"


def test_one_picked_time_for_the_whole_share(share):  # noqa: F811
    from sharkyclips.web import share as S

    project = _project("pub-sheet-when", 2)
    for cid in ("c01", "c02"):
        _rendered(project, cid)
    c = _client()
    at = P.now_utc() + timedelta(days=2)
    plan = c.post(f"/api/share/{project.id}/plan",
                  json={"clips": ["c01", "c02"], "platforms": ["tiktok"], "when": P.iso(at)}).json()
    assert plan["when"] != "now" and plan["count"] == 2
    assert all(p["scheduled"] and p["when"] == plan["when"] for r in plan["rows"] for p in r["platforms"])
    # too soon / not a time: a clear message, nothing planned
    soon = c.post(f"/api/share/{project.id}/plan", json={"clips": ["c01"], "platforms": ["tiktok"],
                                                         "when": P.iso(P.now_utc() + timedelta(seconds=10))})
    assert soon.status_code == 400 and "few minutes" in soon.json()["error"]
    bad = c.post(f"/api/share/{project.id}/plan", json={"clips": ["c01"], "platforms": ["tiktok"], "when": "someday"})
    assert bad.status_code == 400
    r = c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01", "c02"], "platforms": ["tiktok"], "when": P.iso(at)})
    assert r.status_code == 200, r.text
    S.wait_batch(project.id)
    _wait(_idle, 60)
    recs = {cid: (PF.records(project).get(cid) or {}).get("tiktok") or {} for cid in ("c01", "c02")}
    assert all(x.get("status") in ("scheduled", "ready") for x in recs.values()), recs
    assert all(P.parse(x.get("publish_at") or x.get("remind_at")) >= at - timedelta(minutes=1) for x in recs.values()), recs


def test_the_sample_project_is_never_shared(share, monkeypatch):  # noqa: F811
    from sharkyclips import sample

    project = _project("pub-sheet-sample", 1)
    _rendered(project, "c01")
    monkeypatch.setattr(sample, "is_sample", lambda p: p.id == project.id)
    r = _client().post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"], "undo_s": 10})
    assert r.status_code == 400 and r.json().get("code") == "sample"


def test_sharing_again_after_skip_really_starts_the_post(share):  # noqa: F811
    """1.2.80 (docs/core-flow-fix.md): the batch runs on its own thread, which lost the "asked for
    by the user" mark, so the earlier Skip (a cancel) blocked the new post job: the clip said
    "Preparing" and failed a minute later with "Preparing this post stopped"."""
    from sharkyclips.web import app as A, share as S

    project = _project("pub-sheet-again", 1)
    _rendered(project, "c01")
    c = _client()
    assert c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"]}).status_code == 200
    S.wait_batch(project.id, 30)
    _wait(_idle, 60)
    first = next(j for j in A.jobs._jobs.values() if j.key == f"post:{project.id}:c01:tiktok")
    # the user pressed Skip on it: the job is cancelled for good (tombstone) and the post too
    with A.jobs._lock:
        A.jobs._tomb(first)
    PF.record(project, "c01", "tiktok", status="cancelled")
    assert c.post(f"/api/share/{project.id}/publish", json={"clips": ["c01"], "platforms": ["tiktok"]}).status_code == 200
    S.wait_batch(project.id, 30)
    _wait(_idle, 60)
    again = [j for j in A.jobs._jobs.values() if j.key == f"post:{project.id}:c01:tiktok" and j.id != first.id]
    assert again and again[-1].status == "done", [(j.id, j.kind, j.status) for j in A.jobs._jobs.values()]
    assert _states(project, ["c01"]) == {"c01": "ready"}

"""1.2.90 Swipe to pick (web/deck.py): the deck, decisions that survive leaving half-way, undo in many
steps, "skip" never deletes anything, a swipe never starts a render, and the picked clips reach (fake)
YouTube exactly once through the normal share path while the skipped ones stay put.

The real browser part (drag, keys, buttons, preloading, layouts) is frontend/scripts/swipe-check.mjs,
run by backend/tests/e2e/swipe_check.py (CI job "Layout (preview = render, axe, browsers)").
"""

from __future__ import annotations

import hashlib
import json

import pytest

from sharkyclips.project import read_json, write_json_atomic
from test_publishing import _client, _drive, _idle, _project, _wait, cfg, yt  # noqa: F401 - fixtures


def _scores(project, scores: dict[str, int | None]) -> None:
    hl = read_json(project.dir / "highlights.json")
    for c in hl["candidates"]:
        if c["id"] in scores:
            c["publish"]["viral_score"] = scores[c["id"]]
    write_json_atomic(project.dir / "highlights.json", hl)


def _renders() -> int:
    from sharkyclips.web import app as A

    return sum(1 for j in A.jobs.jobs() if j.kind in ("render", "export", "cover_burn", "shape"))


def _snapshot(project) -> dict[str, str]:
    """Every file of the project with its content hash (deck.json itself left out; meta.json gets the
    source fingerprint cached by the board's "shared before" check, history.for_project)."""
    return {p.relative_to(project.dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(project.dir.rglob("*")) if p.is_file() and p.name not in ("deck.json", "meta.json")}


@pytest.fixture
def deckproj(cfg):  # noqa: F811
    from test_publishing import _clean_projects

    _clean_projects()
    project = _project("pub-deck", 5)
    _scores(project, {"c01": 40, "c02": 91, "c03": None, "c04": 77, "c05": 63})
    yield project
    _wait(_idle, 60)
    _clean_projects()


def test_deck_is_not_shared_clips_best_score_first(deckproj):
    from sharkyclips import platforms as PF, publishing as P

    PF.record(deckproj, "c05", "tiktok", mode="semi", status="published", posted_at=P.iso(P.now_utc()),
              url="https://www.tiktok.com/@demo/video/1")
    with _client() as c:
        d = c.get(f"/api/deck/{deckproj.id}").json()
    assert [x["id"] for x in d["cards"]] == ["c02", "c04", "c01", "c03"]  # c05 is shared; no score = last
    assert d["position"] == 0 and d["total"] == 4 and d["picked"] == d["skipped"] == 0
    card = d["cards"][0]
    for k in ("title", "duration", "viral_score", "video", "title_choice", "decision"):
        assert k in card, k


def test_decisions_survive_leaving_and_undo_goes_back_many_steps(deckproj):
    with _client() as c:
        base = f"/api/deck/{deckproj.id}"
        assert c.post(f"{base}/decide", json={"clip_id": "c02", "decision": "pick"}).json()["picked"] == 1
        c.post(f"{base}/decide", json={"clip_id": "c04", "decision": "skip"})
        c.post(f"{base}/decide", json={"clip_id": "c05", "decision": "pick"})
        # leave and come back (a new request, the file on disk): it opens where you stopped
        d = c.get(base).json()
        assert d["position"] == 3 and d["cards"][3]["id"] == "c01" and (d["picked"], d["skipped"]) == (2, 1)
        assert d["log"] == ["c02", "c04", "c05"]
        # undo, many steps, newest first
        assert c.post(f"{base}/undo").json()["undone"] == "c05"
        assert c.post(f"{base}/undo").json()["undone"] == "c04"
        d = c.get(base).json()
        assert d["position"] == 1 and d["cards"][1]["id"] == "c04" and d["cards"][1]["decision"] is None
        assert c.post(f"{base}/undo").json()["undone"] == "c02"
        assert c.post(f"{base}/undo").json()["undone"] is None  # nothing left: no error
        # a wrong swipe and an unknown clip are refused clearly
        assert c.post(f"{base}/decide", json={"clip_id": "c02", "decision": "delete"}).status_code == 400
        assert c.post(f"{base}/decide", json={"clip_id": "c99", "decision": "skip"}).status_code == 400


def test_skip_deletes_nothing_and_shows_in_the_skipped_filter(deckproj):
    from test_multipost import _rendered

    _rendered(deckproj, "c01")
    _rendered(deckproj, "c03")
    before = _snapshot(deckproj)
    with _client() as c:
        base = f"/api/deck/{deckproj.id}"
        for cid in ("c02", "c04", "c05", "c01", "c03"):
            c.post(f"{base}/decide", json={"clip_id": cid, "decision": "skip"})
        assert _snapshot(deckproj) == before  # no file deleted, moved or changed
        board = c.get(f"/api/share/{deckproj.id}").json()
        assert {x["id"]: x["deck"] for x in board["clips"]} == {f"c0{i}": "skip" for i in range(1, 6)}
        assert len(board["clips"]) == 5  # still on the board (the "Skipped" filter shows them)
        assert not (deckproj.dir.parent / "_trash" / deckproj.id).exists()  # nothing went to the trash either
        # "Bring back" from the board: the mark goes, the clip is in the deck again
        c.post(f"{base}/restore", json={"clips": ["c01"]})
        d = c.get(base).json()
        assert next(x for x in d["cards"] if x["id"] == "c01")["decision"] is None and d["position"] == 3
        assert "c01" not in d["log"]
        c.post(f"{base}/again")
        assert c.get(base).json()["position"] == 0
    assert _snapshot(deckproj) == before


def test_swiping_never_starts_a_render(deckproj):
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    _wait(_idle, 60)
    n = _renders()
    with _client() as c:
        base = f"/api/deck/{deckproj.id}"
        c.get(base)
        for cid, what in (("c02", "pick"), ("c04", "skip"), ("c01", "pick"), ("c03", "skip")):
            c.post(f"{base}/decide", json={"clip_id": cid, "decision": what})
            c.get(base)
        c.post(f"{base}/undo")
        c.post(f"{base}/restore", json={"clips": ["c04"]})
        c.get(f"/api/share/{deckproj.id}")
    assert _renders() == n
    assert not any(j.project_id == deckproj.id for j in A.jobs.jobs())


def test_picked_clips_reach_fake_youtube_once_skipped_ones_never(yt):  # noqa: F811
    from sharkyclips.web import app as A, easy as WE

    WE.install(A.jobs)
    project = _project("pub-deck-yt", 4)
    _scores(project, {"c01": 70, "c02": 90, "c03": 60, "c04": 80})
    with _client() as c:
        base = f"/api/deck/{project.id}"
        for cid, what in (("c02", "pick"), ("c04", "skip"), ("c01", "pick"), ("c03", "skip")):
            c.post(f"{base}/decide", json={"clip_id": cid, "decision": what})
        d = c.get(base).json()
        picked = [x["id"] for x in d["cards"] if x["decision"] == "pick"]
        assert picked == ["c02", "c01"] and d["position"] == 4
        before = {k: v for k, v in _snapshot(project).items() if k.startswith(("highlights", "review", "source"))}
        # the summary's Share = the share sheet's own call with the picked clips
        r = c.post(f"/api/share/{project.id}/publish", json={"clips": picked, "platforms": ["youtube"], "undo_s": 0})
        assert r.status_code == 200, r.text

        def out():
            _drive(5)
            kinds = {x["id"]: x["status"]["kind"] for x in c.get(f"/api/share/{project.id}").json()["clips"]}
            if "failed" in kinds.values():
                raise AssertionError(kinds)
            return kinds["c02"] == kinds["c01"] == "shared" and _idle()

        _wait(out, 300)
        assert len(yt.videos) == 2
        # Share pressed again (a double click, the sheet opened twice): never a second upload
        c.post(f"/api/share/{project.id}/publish", json={"clips": picked, "platforms": ["youtube"], "undo_s": 0})
        _drive(5)
        _wait(_idle, 120)
        assert len(yt.videos) == 2
        # shared clips leave the deck; the skipped ones are still there, untouched and not uploaded
        d = c.get(base).json()
        assert [x["id"] for x in d["cards"]] == ["c04", "c03"]
        assert all(x["decision"] == "skip" for x in d["cards"])
        hist = c.get("/api/history?platform=youtube").json()
        rows = hist["rows"] if isinstance(hist, dict) else hist
        assert sorted(r["clip_id"] for r in rows if r["project_id"] == project.id) == ["c01", "c02"]
    after = {k: v for k, v in _snapshot(project).items() if k.startswith(("highlights", "source"))}
    assert after == {k: v for k, v in before.items() if k.startswith(("highlights", "source"))}
    assert json.loads((project.dir / "deck.json").read_text())["decisions"]["c04"]["d"] == "skip"

"""1.2.96 Disk space: limit, breakdown, calm warning and the cleanup list the user approves (web/disk_api.py)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from sharkyclips import config, history, trash
from sharkyclips.web import disk_api, space

MB = 1024**2
SHARE: dict[str, list[dict]] = {}


def _proj(pid: str, created: str, source_mb: int, clips_mb: int, shared: int, clips: int, waiting: bool = False) -> Path:
    d = config.workspace_dir() / pid
    shutil.rmtree(d, ignore_errors=True)
    (d / "clips").mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"title": f"Stream {pid}", "created_at": created}), encoding="utf-8")
    (d / "highlights.json").write_text("{}", encoding="utf-8")
    (d / "source.mp4").write_bytes(b"\0" * (source_mb * MB))
    for i in range(clips):
        (d / "clips" / f"c{i + 1:02d}.mp4").write_bytes(b"\0" * (clips_mb * MB // max(1, clips)))
    cards = []
    for i in range(clips):
        posts = {"youtube": {"status": "scheduled"}} if waiting and i == 0 else {}
        cards.append({"id": f"c{i + 1:02d}", "status": {"shared": i < shared}, "posts": posts})
    SHARE[pid] = cards
    return d


def _tree() -> dict[str, int]:
    out = {}
    for p in config.workspace_dir().rglob("*"):
        if p.is_file():
            out[str(p)] = p.stat().st_size
    return out


@pytest.fixture
def disk(monkeypatch):
    monkeypatch.setattr(space, "_cards", lambda project: SHARE.get(project.id, []))
    monkeypatch.setattr(disk_api, "_free", lambda path: 500 * 1024**3)
    for d in config.workspace_dir().glob("dsk-*"):
        shutil.rmtree(d, ignore_errors=True)
    trash.empty()
    SHARE.clear()
    _proj("dsk-a", "2026-10-02T10:00:00", 5, 2, shared=2, clips=2)  # all shared
    _proj("dsk-b", "2026-11-20T10:00:00", 4, 2, shared=1, clips=1)  # all shared, newer
    _proj("dsk-c", "2026-09-01T10:00:00", 3, 3, shared=1, clips=3)  # oldest, 2 clips not shared
    _proj("dsk-d", "2026-08-01T10:00:00", 6, 1, shared=0, clips=1)  # nothing shared: not offered
    _proj("dsk-e", "2026-08-15T10:00:00", 2, 1, shared=1, clips=1, waiting=True)  # a post needs the files
    config.update(disk_limit_gb=0)
    yield
    config.update(disk_limit_gb=0)
    for d in config.workspace_dir().glob("dsk-*"):
        shutil.rmtree(d, ignore_errors=True)
    trash.empty()


def test_breakdown_adds_up(disk):
    models = config.config_dir() / "models" / "dsk-test"
    models.mkdir(parents=True, exist_ok=True)
    (models / "m.onnx").write_bytes(b"\0" * MB)
    try:
        before = disk_api.overview()["sizes"]  # other tests' projects may share this folder: compare
        trash.trash_source("dsk-d")  # 6 MB into the trash
        d = disk_api.overview()
        s = d["sizes"]
        assert s["sources"] >= (5 + 4 + 3 + 2) * MB
        assert before["sources"] - s["sources"] == 6 * MB
        assert s["trash"] - before["trash"] >= 6 * MB
        assert s["made"] >= 9 * MB - 10
        parts = disk_api._project_parts(trash.get_project("dsk-a"))
        assert parts["source"] == 5 * MB and parts["made"] >= 2 * MB - 10 and parts["total"] > 7 * MB
        assert s["models"] >= MB
        assert s["projects"] > 0  # the JSON files
        assert d["used"] == sum(s.values())
    finally:
        shutil.rmtree(models)


def test_warnings_come_at_the_right_time(disk, monkeypatch):
    assert disk_api.overview()["warn"] == []
    # a fixed amount: other tests' files in the shared projects folder may grow while this runs
    used = 3 * 1024**3
    free = 500 * 1024**3
    config.update(disk_limit_gb=round(used / 1024**3 / 0.8, 4))  # 80 % used: calm
    assert disk_api._judge(used, free)["warn"] == []
    config.update(disk_limit_gb=round(used / 1024**3 / 0.95, 4))  # 95 %: near the limit
    assert disk_api._judge(used, free)["warn"] == ["near_limit"]
    config.update(disk_limit_gb=round(used / 1024**3 / 1.5, 4))  # over it
    assert disk_api._judge(used, free)["warn"] == ["over_limit"]
    config.update(disk_limit_gb=0.000001)  # and the real overview judges with the same rule
    assert disk_api.overview()["warn"] == ["over_limit"]
    config.update(disk_limit_gb=0)
    monkeypatch.setattr(disk_api, "_free", lambda path: 9 * 1024**3)  # under 10 GB free on the drive
    assert disk_api.overview()["warn"] == ["low_free"]
    monkeypatch.setattr(disk_api, "_free", lambda path: 11 * 1024**3)
    assert disk_api.overview()["warn"] == []


def test_suggestion_order_and_ticks(disk):
    items = disk_api.suggestions()["items"]
    assert [i["id"] for i in items if i["kind"] != "trash"] == [
        "source:dsk-a", "source:dsk-b",  # 1. sources of fully shared projects (oldest first)
        "files:dsk-c", "files:dsk-a", "files:dsk-b",  # 2. oldest shared projects
    ]
    by = {i["id"]: i for i in items}
    assert by["files:dsk-c"]["checked"] is False and by["files:dsk-c"]["unshared"] == 2  # not shared yet: unticked
    assert by["source:dsk-a"]["checked"] and by["files:dsk-a"]["checked"]
    assert by["files:dsk-a"]["bytes"] < 3 * MB  # its source is step 1: not counted twice
    assert by["files:dsk-c"]["bytes"] >= 6 * MB - 10
    assert not any("dsk-d" in i["id"] or "dsk-e" in i["id"] for i in items)  # nothing shared / post waiting
    trash.trash_source("dsk-d")
    items = disk_api.suggestions()["items"]
    assert items[-1]["kind"] == "trash" and items[-1]["checked"] is False  # 3. the trash, last, unticked


def test_nothing_goes_without_ok(disk):
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    before = _tree()
    c = TestClient(app)
    assert c.get("/api/disk/overview").status_code == 200
    assert c.get("/api/disk/suggestions").status_code == 200
    assert c.get("/api/disk/status").status_code == 200
    assert c.post("/api/disk/clean", json={"ids": ["source:dsk-a"]}).status_code == 400  # no confirm
    assert c.post("/api/disk/clean", json={"confirm": True, "ids": ["source:dsk-d"]}).status_code == 400  # not offered
    assert c.post("/api/disk/clean", json={"confirm": True, "ids": []}).status_code == 400
    assert _tree() == before
    # no timer, job or startup step cleans by itself: clean() is called from the confirmed API only
    pkg = Path(disk_api.__file__).parents[1]
    callers = [p for p in pkg.rglob("*.py") if "disk_api.clean(" in p.read_text(encoding="utf-8")
               or ("clean(ids)" in p.read_text(encoding="utf-8") and p.name != "disk_api.py")]
    assert callers == []


def test_clean_goes_to_the_trash_and_keeps_the_history(disk):
    posts = [{"key": "k1", "project_id": "dsk-a", "clip_id": "c01", "platform": "youtube", "url": "https://y/1"}]
    history._save({**history.load(), "posts": posts})
    res = disk_api.clean(["source:dsk-a", "files:dsk-b"])
    assert res["failed"] == [] and set(res["done"]) == {"source:dsk-a", "files:dsk-b"}
    a, b = config.workspace_dir() / "dsk-a", config.workspace_dir() / "dsk-b"
    assert not (a / "source.mp4").exists() and (a / "clips" / "c01.mp4").exists()  # only what was ticked
    assert not (b / "source.mp4").exists() and not (b / "clips").exists()
    for d in (a, b):  # the project itself stays: board, titles, what was shared
        assert (d / "meta.json").is_file() and (d / "highlights.json").is_file()
    assert history.load()["posts"] == posts  # upload history kept
    items = trash.items()
    assert {r["project_id"] for r in items} == {"dsk-a", "dsk-b"} and all(r["kind"] == "cleanup" for r in items)
    assert all(trash.view(r)["restorable"] and trash.view(r)["days_left"] >= 1 for r in items)  # trash rules
    trash.restore(next(r["id"] for r in items if r["project_id"] == "dsk-a"))
    assert (a / "source.mp4").is_file()
    # the trash step is the only one that deletes for good
    left = disk_api.suggestions()["items"]
    assert left[-1]["kind"] == "trash"
    res = disk_api.clean(["trash"])
    assert res["freed"] > 0 and trash.items() == []


def test_limit_api(disk):
    from fastapi.testclient import TestClient

    from sharkyclips.web.app import app

    c = TestClient(app)
    assert c.put("/api/disk/limit", json={"gb": 50}).json()["limit_gb"] == 50
    assert c.put("/api/disk/limit", json={"gb": -1}).status_code == 400
    assert c.put("/api/disk/limit", json={"gb": 0}).json()["limit_gb"] == 0

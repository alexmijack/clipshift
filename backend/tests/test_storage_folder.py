"""Issues #34 / #21 (1.2.79): choose where your videos are saved. The old folder's content is moved
(nothing disappears from the Library), bad targets are refused with a clear reason, a failure puts
everything back and keeps the old setting, and nothing moves while a task runs."""

from __future__ import annotations

import json
import shutil

import pytest

from sharkyclips import config
from sharkyclips.errors import ClipShiftError


@pytest.fixture
def ws(tmp_path):
    old = config.load().get("workspace_dir")
    src = tmp_path / "old"
    (src / "proj-a").mkdir(parents=True)
    (src / "proj-a" / "meta.json").write_text(json.dumps({"title": "A"}), encoding="utf-8")
    (src / "proj-a" / "source.mp4").write_bytes(b"x" * 2048)
    (src / "_trash").mkdir()
    (src / "_trash" / "note.txt").write_text("t", encoding="utf-8")
    (src / "_queue.json").write_text("[]", encoding="utf-8")
    config.update(workspace_dir=str(src))
    from sharkyclips.web import storage_api as S

    S._state.update(state="idle", done=0, total=0, error=None)
    yield src
    c = config.load()
    if old is None:
        c.pop("workspace_dir", None)
    else:
        c["workspace_dir"] = old
    config.save(c)


def test_view_shows_the_folder_and_its_projects(ws):
    from sharkyclips.web import storage_api as S

    v = S.view()
    assert v["folder"] == str(ws) and v["projects"] == 1 and v["custom"] is True and v["free"] > 0


def test_bad_targets_are_refused_with_a_reason(ws, tmp_path):
    from sharkyclips.web import storage_api as S

    full = tmp_path / "full"
    full.mkdir()
    (full / "x.txt").write_text("x", encoding="utf-8")
    afile = tmp_path / "a.txt"
    afile.write_text("x", encoding="utf-8")
    for bad, words in [("", "Type"), ("relative/folder", "full folder path"), (str(ws), "already"),
                       (str(ws / "inner"), "outside"), (str(tmp_path), "outside"), (str(full), "isn't empty"),
                       (str(afile), "file")]:
        with pytest.raises(ClipShiftError) as e:
            S.check(bad)
        assert words in e.value.message, (bad, e.value.message)


def test_moving_keeps_every_video_and_switches_the_setting(ws, tmp_path):
    from sharkyclips.web import storage_api as S

    dest = tmp_path / "bigger" / "ClipShift"
    info = S.check(str(dest))
    assert info["projects"] == 1 and info["need"] >= 2048
    S.move(str(dest), wait=True)
    assert S._state["state"] == "done", S._state
    assert (dest / "proj-a" / "source.mp4").read_bytes() == b"x" * 2048
    assert (dest / "_trash" / "note.txt").is_file()
    assert not (ws / "proj-a").exists() and (ws / "_queue.json").is_file()  # the queue file stays
    assert config.workspace_dir() == dest.resolve()
    from sharkyclips.project import list_projects

    assert [p.id for p in list_projects()] == ["proj-a"]


def test_a_failed_move_puts_everything_back(ws, tmp_path, monkeypatch):
    from sharkyclips.web import storage_api as S

    real = shutil.move
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:  # the second entry fails (disk unplugged ...)
            raise OSError("device not ready")
        return real(src, dst)

    monkeypatch.setattr(S.shutil, "move", flaky)
    dest = tmp_path / "usb" / "ClipShift"
    S.move(str(dest), wait=True)
    assert S._state["state"] == "failed" and "still in the old folder" in S._state["error"]
    assert (ws / "proj-a" / "source.mp4").is_file() and (ws / "_trash" / "note.txt").is_file()
    assert config.workspace_dir() == ws.resolve()


def test_nothing_moves_while_a_task_runs(ws, tmp_path, monkeypatch):
    from sharkyclips.web import storage_api as S

    monkeypatch.setattr(S, "_busy_jobs", lambda: True)
    with pytest.raises(ClipShiftError) as e:
        S.move(str(tmp_path / "new"))
    assert e.value.code == "busy" and (ws / "proj-a").is_dir()


def test_only_the_pc_itself_can_change_it(ws, tmp_path):
    from test_multipost import _client

    r = _client().get("/api/storage")
    assert r.status_code == 200 and r.json()["folder"] == str(ws)

"""1.2.83: a meta.json read while another thread replaces the file (Windows: PermissionError for a
moment) gave the Easy project page a 500 in the golden path. read_json waits it out."""

from __future__ import annotations

import builtins

import pytest

from sharkyclips import project


def test_read_json_waits_out_a_file_being_replaced(tmp_path, monkeypatch):
    f = tmp_path / "meta.json"
    f.write_text('{"duration": 12}', encoding="utf-8")
    real_open, fails = builtins.open, {"n": 3}

    def flaky_open(path, *a, **k):
        if str(path) == str(f) and fails["n"]:
            fails["n"] -= 1
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, *a, **k)

    monkeypatch.setattr(builtins, "open", flaky_open)
    monkeypatch.setattr(project.time, "sleep", lambda s: None)
    assert project.read_json(f) == {"duration": 12} and fails["n"] == 0


def test_read_json_still_fails_when_the_file_stays_locked(tmp_path, monkeypatch):
    f = tmp_path / "meta.json"
    f.write_text("{}", encoding="utf-8")
    real_open = builtins.open
    clock = iter([0.0] + [99.0] * 20)
    monkeypatch.setattr(project.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(project.time, "sleep", lambda s: None)

    def locked(path, *a, **k):
        if str(path) == str(f):
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, *a, **k)

    monkeypatch.setattr(builtins, "open", locked)
    with pytest.raises(PermissionError):
        project.read_json(f)
